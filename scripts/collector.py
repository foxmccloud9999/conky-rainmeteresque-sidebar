#!/usr/bin/env python3
"""Asynchronous system/media/weather data collector for Conky Rainmeter-esque Sidebar.

Collects slower or external metrics (MPRIS media, PipeWire/PulseAudio volume,
mounted disks, ping, local/external IPs, Open-Meteo weather, Trash size) on
staggered intervals and atomically writes a native Lua table to state.lua.
"""

from __future__ import annotations

import argparse
import datetime
import hashlib
import json
import os
import platform
import re
import shutil
import signal
import socket
import subprocess
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

try:
    from gi.repository import Gio, GLib  # type: ignore
    HAS_GIO = True
except Exception:
    HAS_GIO = False


WMO_CODES: Dict[int, Tuple[str, str]] = {
    0: ("Clear", "sun"),
    1: ("Mainly Clear", "sun"),
    2: ("Partly Cloudy", "partly_cloudy"),
    3: ("Overcast", "cloud"),
    45: ("Fog", "fog"),
    48: ("Rime Fog", "fog"),
    51: ("Light Drizzle", "showers"),
    53: ("Drizzle", "showers"),
    55: ("Dense Drizzle", "showers"),
    56: ("Freezing Drizzle", "showers"),
    57: ("Freezing Drizzle", "showers"),
    61: ("Light Rain", "showers"),
    63: ("Rain", "rain"),
    65: ("Heavy Rain", "rain"),
    66: ("Freezing Rain", "rain"),
    67: ("Freezing Rain", "rain"),
    71: ("Light Snow", "snow"),
    73: ("Snow", "snow"),
    75: ("Heavy Snow", "snow"),
    77: ("Snow Grains", "snow"),
    80: ("Showers", "showers"),
    81: ("Showers", "showers"),
    82: ("Heavy Showers", "rain"),
    85: ("Snow Showers", "snow"),
    86: ("Heavy Snow", "snow"),
    95: ("Thunderstorm", "storm"),
    96: ("Thunderstorm", "storm"),
    99: ("Severe Storm", "storm"),
}


def run_cmd(cmd: List[str], timeout: float = 2.5) -> Tuple[int, str]:
    try:
        res = subprocess.run(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            timeout=timeout,
            check=False,
        )
        return res.returncode, res.stdout.strip()
    except Exception:
        return 1, ""


NWS_HEADERS: Dict[str, str] = {
    "User-Agent": "(conky-rainmeteresque-sidebar, https://github.com)",
    "Accept": "application/geo+json",
}


def http_get_text(
    url: str,
    timeout: float = 5.0,
    headers: Optional[Dict[str, str]] = None,
) -> Optional[str]:
    req_headers = {"User-Agent": "conky-rainmeteresque-sidebar/1.0"}
    if headers:
        req_headers.update(headers)
    req = urllib.request.Request(url, headers=req_headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.read().decode("utf-8", errors="replace").strip()
    except Exception:
        return None


def http_get_json(
    url: str,
    timeout: float = 5.0,
    headers: Optional[Dict[str, str]] = None,
) -> Optional[Dict[str, Any]]:
    raw = http_get_text(url, timeout=timeout, headers=headers)
    if not raw:
        return None
    try:
        data = json.loads(raw)
        return data if isinstance(data, dict) else None
    except Exception:
        return None


def lua_escape(s: str) -> str:
    return (
        s.replace("\\", "\\\\")
        .replace('"', '\\"')
        .replace("\n", "\\n")
        .replace("\r", "")
    )


def to_lua(val: Any, indent: int = 0) -> str:
    pad = "    " * indent
    if val is None:
        return "nil"
    if isinstance(val, bool):
        return "true" if val else "false"
    if isinstance(val, (int, float)):
        return repr(val)
    if isinstance(val, str):
        return f'"{lua_escape(val)}"'
    if isinstance(val, list):
        if not val:
            return "{}"
        lines = ["{"]
        for item in val:
            lines.append(f"{pad}    {to_lua(item, indent + 1)},")
        lines.append(f"{pad}}}")
        return "\n".join(lines)
    if isinstance(val, dict):
        if not val:
            return "{}"
        lines = ["{"]
        for k, v in val.items():
            if v is None:
                continue
            lines.append(f"{pad}    {k} = {to_lua(v, indent + 1)},")
        lines.append(f"{pad}}}")
        return "\n".join(lines)
    return "nil"


def format_bytes_human(num_bytes: int) -> str:
    if num_bytes <= 0:
        return "Empty"
    units = ["B", "KB", "MB", "GB", "TB"]
    val = float(num_bytes)
    idx = 0
    while val >= 1024.0 and idx < len(units) - 1:
        val /= 1024.0
        idx += 1
    if idx == 0:
        return f"{int(val)} B"
    return f"{val:.1f} {units[idx]}"


def collect_volume() -> Dict[str, Any]:
    # Prefer PipeWire wpctl
    rc, out = run_cmd(["wpctl", "get-volume", "@DEFAULT_AUDIO_SINK@"], timeout=1.5)
    if rc == 0 and out:
        m = re.search(r"Volume:\s*([0-9.]+)", out)
        if m:
            level = int(round(float(m.group(1)) * 100))
            muted = "[MUTED]" in out
            return {"level": max(0, min(100, level)), "muted": muted}

    # Fallback to PulseAudio pactl
    rc_v, out_v = run_cmd(["pactl", "get-sink-volume", "@DEFAULT_SINK@"], timeout=1.5)
    rc_m, out_m = run_cmd(["pactl", "get-sink-mute", "@DEFAULT_SINK@"], timeout=1.5)
    if rc_v == 0 and out_v:
        m = re.search(r"(\d+)%", out_v)
        if m:
            level = int(m.group(1))
            muted = rc_m == 0 and ("yes" in out_m.lower())
            return {"level": max(0, min(150, level)), "muted": muted}

    return {"level": 0, "muted": False}


def collect_sysinfo_static() -> Dict[str, str]:
    hostname = socket.gethostname() or "--"
    kernel = platform.release() or "--"
    os_name = "Linux"
    os_release = Path("/etc/os-release")
    if os_release.is_file():
        kv: Dict[str, str] = {}
        for line in os_release.read_text(encoding="utf-8", errors="ignore").splitlines():
            if "=" in line:
                k, v = line.split("=", 1)
                kv[k.strip()] = v.strip().strip('"').strip("'")
        os_name = kv.get("PRETTY_NAME") or (
            f"{kv.get('NAME', 'Linux')} {kv.get('VERSION', '')}".strip()
        )
        ver_id = kv.get("VERSION_ID", "").strip()
        if ver_id and ver_id not in os_name:
            os_name = f"{os_name} {ver_id}"
    return {
        "hostname": hostname,
        "os": os_name,
        "kernel": kernel,
    }


def collect_updates() -> Tuple[int, str]:
    pkg_count = 0
    staged_ostree = False
    is_ostree = Path("/run/ostree-booted").exists()

    if shutil.which("mintupdate-cli"):
        rc, out = run_cmd(["mintupdate-cli", "list"], timeout=8.0)
        if rc == 0:
            pkg_count = sum(1 for ln in out.splitlines() if ln.strip())
        else:
            rc2, out2 = run_cmd(
                ["apt-get", "-s", "-o", "Debug::NoLocking=true", "upgrade"],
                timeout=8.0,
            )
            if rc2 == 0:
                pkg_count = sum(1 for ln in out2.splitlines() if ln.startswith("Inst "))
    elif shutil.which("apt-get"):
        rc2, out2 = run_cmd(
            ["apt-get", "-s", "-o", "Debug::NoLocking=true", "upgrade"],
            timeout=8.0,
        )
        if rc2 == 0:
            pkg_count = sum(1 for ln in out2.splitlines() if ln.startswith("Inst "))
    elif is_ostree and shutil.which("rpm-ostree"):
        # Non-locking check for a staged/pending atomic OS image update
        rc_os, out_os = run_cmd(["rpm-ostree", "status", "--json"], timeout=5.0)
        if rc_os == 0 and out_os:
            try:
                data = json.loads(out_os)
                for dep in data.get("deployments") or []:
                    if not dep.get("booted") and (dep.get("staged") or dep.get("pending")):
                        staged_ostree = True
                        pkg_count = 1
                        break
            except Exception:
                pass
    elif not is_ostree and shutil.which("dnf5"):
        rc_d, out_d = run_cmd(["dnf5", "check-upgrade", "-q", "--cacheonly"], timeout=8.0)
        if rc_d == 100 and out_d:
            pkg_count = sum(
                1
                for ln in out_d.splitlines()
                if ln.strip() and not ln.startswith(("Last metadata", "Obsoleting", "Security"))
            )
    elif not is_ostree and shutil.which("dnf"):
        rc_d, out_d = run_cmd(["dnf", "check-update", "-q", "-C"], timeout=8.0)
        if rc_d == 100 and out_d:
            pkg_count = sum(
                1
                for ln in out_d.splitlines()
                if ln.strip() and not ln.startswith(("Last metadata", "Obsoleting", "Security"))
            )
    elif shutil.which("checkupdates"):
        rc_p, out_p = run_cmd(["checkupdates"], timeout=8.0)
        if rc_p == 0 and out_p:
            pkg_count = sum(1 for ln in out_p.splitlines() if ln.strip())
    elif shutil.which("zypper"):
        rc_z, out_z = run_cmd(["zypper", "--non-interactive", "list-updates"], timeout=8.0)
        if rc_z == 0 and out_z:
            pkg_count = sum(
                1 for ln in out_z.splitlines() if ln.strip().startswith("v |")
            )

    flatpak_count = 0
    if shutil.which("flatpak"):
        rc_fp, out_fp = run_cmd(
            ["flatpak", "remote-ls", "--updates", "--columns=application"],
            timeout=5.0,
        )
        if rc_fp == 0 and out_fp:
            flatpak_count = sum(1 for ln in out_fp.splitlines() if ln.strip())

    total = pkg_count + flatpak_count
    if staged_ostree and flatpak_count == 0:
        text = "1 OS update staged."
    elif total == 1:
        text = "1 update pending."
    else:
        text = f"{total} updates pending."
    return total, text


DISK_SKIP_TARGETS = ("/boot", "/boot/efi", "/boot/grub", "/efi", "/recovery", "/usr")
DISK_SKIP_PREFIXES = (
    "/snap",
    "/var/snap",
    "/var/lib/containers",
    "/var/lib/docker",
    "/var/lib/flatpak",
    "/var/roothome",
)
DISK_SKIP_DEV_TOKENS = ("/dev/loop", "/dev/zram", "/dev/sr")


def _unescape_mount_field(field: str) -> str:
    return re.sub(r"\\([0-7]{3})", lambda m: chr(int(m.group(1), 8)), field)


def _iter_local_block_mounts() -> List[Tuple[str, int, int, str]]:
    mounts: List[Tuple[str, int, int, str]] = []
    try:
        with open("/proc/self/mounts", "r", encoding="utf-8", errors="ignore") as f:
            raw_lines = f.readlines()
    except OSError:
        raw_lines = None

    if raw_lines is not None:
        for line in raw_lines:
            parts = line.split()
            if len(parts) < 2:
                continue
            src = _unescape_mount_field(parts[0])
            target = _unescape_mount_field(parts[1])
            if not src.startswith("/dev/"):
                continue
            if any(tok in src for tok in DISK_SKIP_DEV_TOKENS):
                continue
            if target in DISK_SKIP_TARGETS or target.startswith(DISK_SKIP_PREFIXES):
                continue
            try:
                st = os.statvfs(target)
            except OSError:
                continue
            frsize = st.f_frsize or st.f_bsize
            total_b = st.f_blocks * frsize
            used_b = max(0, (st.f_blocks - st.f_bfree) * frsize)
            mounts.append((src, total_b, used_b, target))
        return mounts

    # Fallback if /proc/self/mounts cannot be read: parse stdout even if df exits non-zero
    _, out = run_cmd(
        ["df", "-l", "-B1", "--output=source,size,used,target"],
        timeout=2.0,
    )
    if not out:
        return []
    for line in out.splitlines()[1:]:
        parts = line.split(None, 3)
        if len(parts) < 4:
            continue
        src, size_s, used_s, target = parts
        try:
            total_b = int(size_s)
            used_b = int(used_s)
        except ValueError:
            continue
        mounts.append((src, total_b, used_b, target))
    return mounts


def collect_disks(max_drives: int, extra_mounts: Optional[List[str]] = None) -> List[Dict[str, Any]]:
    by_dev: Dict[str, Dict[str, Any]] = {}
    has_real_root = False
    gb = 1024.0 ** 3

    def mount_priority(target: str) -> Tuple[int, int, str]:
        if target == "/":
            return (0, 1, target)
        if target == "/home":
            return (1, len(target), target)
        if target == "/sysroot":
            return (2, len(target), target)
        if target == "/var/home":
            return (3, len(target), target)
        if target == "/var":
            return (4, len(target), target)
        if target == "/etc":
            return (9, len(target), target)
        return (5, len(target), target)

    for src, total_b, used_b, target in _iter_local_block_mounts():
        if not src.startswith("/dev/"):
            continue
        if any(tok in src for tok in DISK_SKIP_DEV_TOKENS):
            continue
        if target in DISK_SKIP_TARGETS or target.startswith(DISK_SKIP_PREFIXES):
            continue
        if total_b <= 0:
            continue

        # Ignore tiny special partitions under 1 GB
        if total_b < (1024 ** 3):
            continue

        if target == "/":
            has_real_root = True

        try:
            dev_key = os.path.realpath(src)
        except OSError:
            dev_key = src

        prev = by_dev.get(dev_key)
        # Prefer canonical mountpoint when the same block device is bind-mounted
        if prev and mount_priority(prev["target"]) <= mount_priority(target):
            continue

        by_dev[dev_key] = {
            "target": target,
            "used_gb": round(used_b / gb, 1),
            "total_gb": round(total_b / gb, 1),
            "ratio": round(min(1.0, max(0.0, used_b / total_b)), 4),
        }

    # Drop devices whose only seen mountpoint was /etc unless no other disks exist
    filtered = [d for d in by_dev.values() if d["target"] != "/etc"] or list(by_dev.values())

    def sort_key(item: Dict[str, Any]) -> Tuple[int, str]:
        t = item["target"]
        if t == "/":
            return (0, t)
        if not has_real_root and t in ("/sysroot", "/var/home", "/var"):
            return (0, t)
        if t == "/home":
            return (1, t)
        return (2, t)

    items = sorted(filtered, key=sort_key)[:max_drives]
    seen_targets = {item["target"] for item in items}
    result: List[Dict[str, Any]] = []
    ostree_root_labeled = False
    for item in items:
        t = item["target"]
        if t in ("/", "/home"):
            label = t
        elif not has_real_root and not ostree_root_labeled and t in ("/sysroot", "/var/home", "/var"):
            # Fedora Atomic / OSTree / composefs backing system drive
            label = "/"
            ostree_root_labeled = True
        else:
            label = os.path.basename(t) or t
        result.append(
            {
                "label": label,
                "used_gb": item["used_gb"],
                "total_gb": item["total_gb"],
                "ratio": item["ratio"],
            }
        )

    for mount_path in extra_mounts or []:
        raw_mp = mount_path.strip()
        if not raw_mp:
            continue
        mp = os.path.normpath(raw_mp)
        if not mp or mp in seen_targets:
            continue
        rc_m, out_m = run_cmd(
            ["df", "-B1", "--output=size,used,target", mp],
            timeout=2.0,
        )
        added = False
        if rc_m == 0 and out_m:
            lines_m = out_m.splitlines()[1:]
            if lines_m:
                parts_m = lines_m[0].split(None, 2)
                if len(parts_m) >= 3 and os.path.normpath(parts_m[2]) == mp:
                    try:
                        total_b = int(parts_m[0])
                        used_b = int(parts_m[1])
                        if total_b > 0:
                            result.append(
                                {
                                    "label": mp,
                                    "used_gb": round(used_b / gb, 1),
                                    "total_gb": round(total_b / gb, 1),
                                    "ratio": round(min(1.0, max(0.0, used_b / total_b)), 4),
                                }
                            )
                            seen_targets.add(mp)
                            added = True
                    except ValueError:
                        pass
        if not added:
            result.append(
                {
                    "label": mp,
                    "offline": True,
                    "used_gb": 0.0,
                    "total_gb": 0.0,
                    "ratio": 0.0,
                }
            )
            seen_targets.add(mp)

    return result


def collect_local_net() -> Tuple[Optional[str], str, str]:
    iface4: Optional[str] = None
    local_ipv4 = "--"
    rc4, out4 = run_cmd(["ip", "-4", "route", "get", "1.1.1.1"], timeout=1.5)
    if rc4 == 0 and out4:
        m_dev = re.search(r"\bdev\s+(\S+)", out4)
        m_src = re.search(r"\bsrc\s+([0-9.]+)", out4)
        if m_dev and m_src:
            iface4, local_ipv4 = m_dev.group(1), m_src.group(1)

    if local_ipv4 == "--":
        rc_b4, out_b4 = run_cmd(["ip", "-4", "-brief", "addr"], timeout=1.5)
        if rc_b4 == 0 and out_b4:
            for line in out_b4.splitlines():
                parts = line.split()
                if (
                    len(parts) >= 3
                    and parts[0] != "lo"
                    and not parts[0].startswith(("docker", "veth", "br-"))
                    and "UP" in parts[1]
                ):
                    iface4 = parts[0]
                    local_ipv4 = parts[2].split("/")[0]
                    break

    iface6: Optional[str] = None
    local_ipv6 = "--"
    rc6, out6 = run_cmd(["ip", "-6", "route", "get", "2606:4700:4700::1111"], timeout=1.5)
    if rc6 == 0 and out6:
        m_dev = re.search(r"\bdev\s+(\S+)", out6)
        m_src = re.search(r"\bsrc\s+([0-9a-fA-F:]+)", out6)
        if m_dev and m_src and not m_src.group(1).lower().startswith("fe80:"):
            iface6, local_ipv6 = m_dev.group(1), m_src.group(1)

    if local_ipv6 == "--":
        rc_b6, out_b6 = run_cmd(["ip", "-6", "-brief", "addr"], timeout=1.5)
        if rc_b6 == 0 and out_b6:
            for line in out_b6.splitlines():
                parts = line.split()
                if (
                    len(parts) >= 3
                    and parts[0] != "lo"
                    and not parts[0].startswith(("docker", "veth", "br-"))
                    and "UP" in parts[1]
                ):
                    for tok in parts[2:]:
                        addr = tok.split("/")[0]
                        if ":" in addr and not addr.lower().startswith("fe80:"):
                            iface6 = parts[0]
                            local_ipv6 = addr
                            break
                    if local_ipv6 != "--":
                        break

    return (iface4 or iface6), local_ipv4, local_ipv6


def collect_ping(host: str) -> str:
    rc, out = run_cmd(["ping", "-c", "1", "-W", "2", host], timeout=2.5)
    if rc == 0 and out:
        m = re.search(r"time=([0-9.]+)\s*ms", out)
        if m:
            return f"{int(round(float(m.group(1))))} ms"
    return "--"


def collect_trash_size() -> str:
    trash_files = Path.home() / ".local" / "share" / "Trash" / "files"
    if not trash_files.exists():
        return "Empty"
    total = 0
    try:
        for root, _, files in os.walk(trash_files):
            for name in files:
                try:
                    total += (Path(root) / name).lstat().st_size
                except OSError:
                    pass
    except OSError:
        return "Empty"
    return format_bytes_human(total)


class MediaCollector:
    """Reads active MPRIS2 player over session D-Bus and caches album art."""

    def __init__(self, state_dir: Path) -> None:
        self.state_dir = state_dir
        self.last_art_url: str = ""
        self.cached_art_path: str = ""
        self._bus = None
        if HAS_GIO:
            try:
                self._bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
            except Exception:
                self._bus = None

    def _cache_art(self, art_url: str) -> str:
        if not art_url:
            return ""
        if art_url == self.last_art_url and self.cached_art_path and os.path.exists(self.cached_art_path):
            return self.cached_art_path

        for old in self.state_dir.glob("art.*"):
            try:
                old.unlink()
            except OSError:
                pass

        digest = hashlib.md5(art_url.encode("utf-8")).hexdigest()[:10]
        target_path = ""

        if art_url.startswith("file://"):
            src_path = urllib.parse.unquote(urllib.parse.urlparse(art_url).path)
            if os.path.isfile(src_path):
                ext = Path(src_path).suffix or ".img"
                dst = self.state_dir / f"art.{digest}{ext}"
                try:
                    shutil.copyfile(src_path, dst)
                    target_path = str(dst)
                except OSError:
                    target_path = ""
        elif art_url.startswith("http://") or art_url.startswith("https://"):
            req = urllib.request.Request(
                art_url,
                headers={"User-Agent": "conky-rainmeteresque-sidebar/1.0"},
            )
            try:
                with urllib.request.urlopen(req, timeout=4.0) as resp:
                    ctype = (resp.headers.get("Content-Type") or "").lower()
                    ext = ".png" if "png" in ctype else ".jpg"
                    dst = self.state_dir / f"art.{digest}{ext}"
                    dst.write_bytes(resp.read(4 * 1024 * 1024))
                    target_path = str(dst)
            except Exception:
                target_path = ""

        self.last_art_url = art_url
        self.cached_art_path = target_path
        return target_path

    def _query_via_gio(self) -> Optional[Dict[str, Any]]:
        if not self._bus:
            return None
        try:
            res = self._bus.call_sync(
                "org.freedesktop.DBus",
                "/org/freedesktop/DBus",
                "org.freedesktop.DBus",
                "ListNames",
                None,
                GLib.VariantType("(as)"),
                Gio.DBusCallFlags.NONE,
                1000,
                None,
            )
            names = [n for n in res.unpack()[0] if n.startswith("org.mpris.MediaPlayer2.")]
        except Exception:
            return None

        best: Optional[Dict[str, Any]] = None
        for name in names:
            try:
                props_res = self._bus.call_sync(
                    name,
                    "/org/mpris/MediaPlayer2",
                    "org.freedesktop.DBus.Properties",
                    "GetAll",
                    GLib.Variant("(s)", ("org.mpris.MediaPlayer2.Player",)),
                    GLib.VariantType("(a{sv})"),
                    Gio.DBusCallFlags.NONE,
                    1000,
                    None,
                )
                props = props_res.unpack()[0]
            except Exception:
                continue

            status = str(props.get("PlaybackStatus", "Stopped"))
            if status not in ("Playing", "Paused"):
                continue

            meta = props.get("Metadata", {}) or {}
            title = str(meta.get("xesam:title") or "")
            artists = meta.get("xesam:artist") or []
            if isinstance(artists, (list, tuple)):
                artist = ", ".join(str(a) for a in artists if a)
            else:
                artist = str(artists or "")
            art_url = str(meta.get("mpris:artUrl") or "")
            length_us = int(meta.get("mpris:length") or 0)
            pos_us = int(props.get("Position") or 0)

            candidate = {
                "active": True,
                "status": status,
                "title": title,
                "artist": artist,
                "art_url": art_url,
                "length_sec": max(0, length_us // 1_000_000),
                "position_sec": max(0, pos_us // 1_000_000),
            }
            if status == "Playing":
                best = candidate
                break
            if best is None:
                best = candidate

        if not best:
            return {"active": False}

        best["art_path"] = self._cache_art(best.pop("art_url", ""))
        return best

    def _query_via_gdbus(self) -> Dict[str, Any]:
        rc, out = run_cmd(
            [
                "gdbus",
                "call",
                "--session",
                "--dest",
                "org.freedesktop.DBus",
                "--object-path",
                "/org/freedesktop/DBus",
                "--method",
                "org.freedesktop.DBus.ListNames",
            ],
            timeout=1.5,
        )
        if rc != 0 or not out:
            return {"active": False}

        names = re.findall(r"'(org\.mpris\.MediaPlayer2\.[^']+)'", out)
        best: Optional[Dict[str, Any]] = None

        for name in names:
            rc_s, st_out = run_cmd(
                [
                    "gdbus",
                    "call",
                    "--session",
                    "--dest",
                    name,
                    "--object-path",
                    "/org/mpris/MediaPlayer2",
                    "--method",
                    "org.freedesktop.DBus.Properties.Get",
                    "org.mpris.MediaPlayer2.Player",
                    "PlaybackStatus",
                ],
                timeout=1.0,
            )
            if rc_s != 0:
                continue
            status = "Playing" if "Playing" in st_out else ("Paused" if "Paused" in st_out else "Stopped")
            if status not in ("Playing", "Paused"):
                continue

            _, meta_out = run_cmd(
                [
                    "gdbus",
                    "call",
                    "--session",
                    "--dest",
                    name,
                    "--object-path",
                    "/org/mpris/MediaPlayer2",
                    "--method",
                    "org.freedesktop.DBus.Properties.Get",
                    "org.mpris.MediaPlayer2.Player",
                    "Metadata",
                ],
                timeout=1.0,
            )
            _, pos_out = run_cmd(
                [
                    "gdbus",
                    "call",
                    "--session",
                    "--dest",
                    name,
                    "--object-path",
                    "/org/mpris/MediaPlayer2",
                    "--method",
                    "org.freedesktop.DBus.Properties.Get",
                    "org.mpris.MediaPlayer2.Player",
                    "Position",
                ],
                timeout=1.0,
            )

            m_title = re.search(r"'xesam:title':\s*<'([^']*)'>", meta_out)
            m_artist = re.search(r"'xesam:artist':\s*<\[(?:'([^']*)')?", meta_out)
            m_art = re.search(r"'mpris:artUrl':\s*<'([^']*)'>", meta_out)
            m_len = re.search(r"'mpris:length':\s*<(?:int64|uint64)?\s*(\d+)>", meta_out)
            m_pos = re.search(r"(\d+)", pos_out)

            candidate = {
                "active": True,
                "status": status,
                "title": m_title.group(1) if m_title else "",
                "artist": m_artist.group(1) if (m_artist and m_artist.group(1)) else "",
                "art_url": m_art.group(1) if m_art else "",
                "length_sec": int(m_len.group(1)) // 1_000_000 if m_len else 0,
                "position_sec": int(m_pos.group(1)) // 1_000_000 if m_pos else 0,
            }
            if status == "Playing":
                best = candidate
                break
            if best is None:
                best = candidate

        if not best:
            return {"active": False}

        best["art_path"] = self._cache_art(best.pop("art_url", ""))
        return best

    def collect(self) -> Dict[str, Any]:
        if self._bus is not None:
            res = self._query_via_gio()
            if res is not None:
                return res
        return self._query_via_gdbus()


SEVERITY_RANK: Dict[str, int] = {
    "extreme": 0,
    "severe": 1,
    "moderate": 2,
    "minor": 3,
    "unknown": 4,
}

URGENCY_RANK: Dict[str, int] = {
    "immediate": 0,
    "expected": 1,
    "future": 2,
    "past": 3,
    "unknown": 4,
}


def _event_class_rank(event: str) -> int:
    ev = (event or "").lower()
    if "warning" in ev:
        return 0
    if "watch" in ev:
        return 1
    if "advisory" in ev:
        return 2
    if "statement" in ev:
        return 3
    return 4


def _format_alert_until(
    iso_ts: str,
    today: Optional[datetime.date] = None,
    clock_24h: bool = True,
) -> str:
    if not iso_ts:
        return ""
    try:
        dt = datetime.datetime.fromisoformat(iso_ts.replace("Z", "+00:00"))
        if dt.tzinfo is not None:
            dt = dt.astimezone()
    except Exception:
        return ""

    ref_today = today or datetime.datetime.now().date()
    if clock_24h:
        t_str = f"{dt.hour:02d}:{dt.minute:02d}"
    else:
        hour12 = dt.hour % 12 or 12
        ampm = "AM" if dt.hour < 12 else "PM"
        t_str = f"{hour12}:{dt.minute:02d} {ampm}" if dt.minute else f"{hour12} {ampm}"
    if dt.date() == ref_today:
        return f"until {t_str}"
    return f"until {dt.strftime('%a')} {t_str}"


def parse_and_sort_nws_alerts(
    data: Optional[Dict[str, Any]],
    today: Optional[datetime.date] = None,
    limit: int = 8,
    clock_24h: bool = True,
) -> List[Dict[str, Any]]:
    features = (data or {}).get("features")
    if not isinstance(features, list):
        return []

    parsed: List[Tuple[Tuple[int, int, int, str], Dict[str, Any]]] = []
    for feat in features:
        if not isinstance(feat, dict):
            continue
        props = feat.get("properties")
        if not isinstance(props, dict):
            continue
        status = str(props.get("status") or "Actual").strip().lower()
        msg_type = str(props.get("messageType") or "Alert").strip().lower()
        if status != "actual" or msg_type == "cancel":
            continue

        event = str(props.get("event") or "").strip()
        if not event:
            continue
        sev = str(props.get("severity") or "Unknown").strip().lower()
        urg = str(props.get("urgency") or "Unknown").strip().lower()
        until_raw = str(props.get("ends") or props.get("expires") or "").strip()
        until_str = _format_alert_until(until_raw, today=today, clock_24h=clock_24h)

        rank = (
            SEVERITY_RANK.get(sev, 4),
            URGENCY_RANK.get(urg, 4),
            _event_class_rank(event),
            event.lower(),
        )
        parsed.append(
            (
                rank,
                {
                    "event": event,
                    "severity": sev if sev in SEVERITY_RANK else "unknown",
                    "expires_text": until_str,
                },
            )
        )

    parsed.sort(key=lambda item: item[0])

    deduped: List[Dict[str, Any]] = []
    seen: set[str] = set()
    for _, alert in parsed:
        key = alert["event"].lower()
        if key in seen:
            continue
        seen.add(key)
        deduped.append(alert)
        if len(deduped) >= limit:
            break
    return deduped


def nws_desc_to_icon(desc: str, is_day: bool = True) -> str:
    d = (desc or "").lower()
    if any(k in d for k in ("thunder", "t-storm", "storm")):
        return "storm"
    if any(k in d for k in ("snow", "blizzard", "sleet", "ice", "flurr", "wintry", "freezing")):
        return "snow"
    if any(k in d for k in ("heavy rain", "downpour")):
        return "rain"
    if any(k in d for k in ("shower", "drizzle", "sprinkle", "rain")):
        return "showers"
    if any(k in d for k in ("fog", "mist", "haze", "smoke")):
        return "fog"
    if any(k in d for k in ("partly", "mostly sunny", "mostly clear", "few clouds", "scattered")):
        return "partly_cloudy"
    if any(k in d for k in ("cloud", "overcast")):
        return "cloud"
    if any(k in d for k in ("clear", "sunny", "fair")):
        return "sun" if is_day else "moon"
    return "cloud"


def shorten_condition(desc: str) -> str:
    s = (desc or "").strip()
    if not s:
        return "Clear"
    s = re.sub(r"^unknown precipitation\s+and\s+", "", s, flags=re.I).strip()
    if s.lower() == "unknown precipitation":
        return "Precipitation"
    for sep in (" then ", " and Patchy "):
        if sep in s:
            s = s.split(sep, 1)[0].strip()
    if len(s) > 22:
        parts = re.split(r"\s+and\s+", s, maxsplit=1, flags=re.I)
        if len(parts) == 2 and parts[0].strip():
            s = parts[0].strip()
    return s


class WeatherCollector:
    """Resolves location via IP (or city override) and fetches NWS or Open-Meteo weather."""

    def __init__(
        self,
        temp_unit: str,
        city_override: str,
        provider: str = "nws",
        clock_24h: bool = True,
    ) -> None:
        self.temp_unit = "celsius" if temp_unit.lower().startswith("c") else "fahrenheit"
        self.city_override = city_override.strip()
        self.provider = (provider or "nws").strip().lower()
        self.clock_24h = clock_24h
        self.geo_cache: Optional[Tuple[str, float, float, float]] = None  # (city, lat, lon, ts)
        self.nws_meta_cache: Optional[Tuple[str, str, str, str, float]] = None  # (forecast, hourly, station, city, ts)
        self.last_weather: Dict[str, Any] = {
            "city": self.city_override or "Locating…",
            "condition": "Fetching",
            "icon": "cloud",
        }

    def _resolve_geo(self, now: float) -> Optional[Tuple[str, float, float]]:
        if self.geo_cache and (now - self.geo_cache[3] < 3600):
            return self.geo_cache[0], self.geo_cache[1], self.geo_cache[2]

        if self.city_override:
            q = urllib.parse.quote(self.city_override)
            data = http_get_json(f"https://geocoding-api.open-meteo.com/v1/search?name={q}&count=1&format=json")
            results = (data or {}).get("results") or []
            if results:
                r = results[0]
                city = str(r.get("name") or self.city_override)
                lat = float(r["latitude"])
                lon = float(r["longitude"])
                self.geo_cache = (city, lat, lon, now)
                return city, lat, lon

        # Auto-detect by IP
        ipwho = http_get_json("https://ipwho.is/")
        if ipwho and ipwho.get("success") is True and "latitude" in ipwho and "longitude" in ipwho:
            city = str(ipwho.get("city") or ipwho.get("region") or "Local")
            lat = float(ipwho["latitude"])
            lon = float(ipwho["longitude"])
            self.geo_cache = (city, lat, lon, now)
            return city, lat, lon

        ipapi = http_get_json("http://ip-api.com/json/?fields=status,city,lat,lon")
        if ipapi and ipapi.get("status") == "success" and "lat" in ipapi and "lon" in ipapi:
            city = str(ipapi.get("city") or "Local")
            lat = float(ipapi["lat"])
            lon = float(ipapi["lon"])
            self.geo_cache = (city, lat, lon, now)
            return city, lat, lon

        return None

    def _to_target_temp(self, val: Optional[float], unit_is_c: bool) -> Optional[float]:
        if val is None:
            return None
        if unit_is_c and self.temp_unit == "fahrenheit":
            return (val * 9.0 / 5.0) + 32.0
        if (not unit_is_c) and self.temp_unit == "celsius":
            return (val - 32.0) * 5.0 / 9.0
        return float(val)

    def _resolve_nws_meta(
        self, lat: float, lon: float, now: float
    ) -> Optional[Tuple[str, str, str, str]]:
        if self.nws_meta_cache and (now - self.nws_meta_cache[4] < 3600):
            return self.nws_meta_cache[:4]

        pts = http_get_json(
            f"https://api.weather.gov/points/{lat:.4f},{lon:.4f}",
            timeout=6.0,
            headers=NWS_HEADERS,
        )
        props = (pts or {}).get("properties")
        if not isinstance(props, dict):
            return None

        forecast_url = str(props.get("forecast") or "")
        hourly_url = str(props.get("forecastHourly") or "")
        stations_url = str(props.get("observationStations") or "")
        rel = ((props.get("relativeLocation") or {}).get("properties") or {})
        nws_city = str(rel.get("city") or "")

        if not forecast_url:
            return None

        station_url = ""
        if stations_url:
            st_data = http_get_json(stations_url, timeout=6.0, headers=NWS_HEADERS)
            feats = (st_data or {}).get("features") or []
            if feats and isinstance(feats[0], dict):
                station_url = str(feats[0].get("id") or "")

        self.nws_meta_cache = (forecast_url, hourly_url, station_url, nws_city, now)
        return forecast_url, hourly_url, station_url, nws_city

    def _collect_nws(
        self, now: float, ip_city: str, lat: float, lon: float
    ) -> Optional[Dict[str, Any]]:
        meta = self._resolve_nws_meta(lat, lon, now)
        if not meta:
            return None
        forecast_url, hourly_url, station_url, nws_city = meta

        fc_data = http_get_json(forecast_url, timeout=6.0, headers=NWS_HEADERS)
        periods = ((fc_data or {}).get("properties") or {}).get("periods")
        if not isinstance(periods, list) or not periods:
            return None

        is_day_now = bool(periods[0].get("isDaytime", True))
        cur_temp: Optional[float] = None
        cur_cond: str = ""

        # Primary current reading: latest official NWS observation station
        if station_url:
            obs = http_get_json(
                f"{station_url.rstrip('/')}/observations/latest",
                timeout=6.0,
                headers=NWS_HEADERS,
            )
            obs_props = (obs or {}).get("properties")
            if isinstance(obs_props, dict):
                t_val = (obs_props.get("temperature") or {}).get("value")
                if t_val is not None:
                    try:
                        cur_temp = self._to_target_temp(float(t_val), unit_is_c=True)
                    except (TypeError, ValueError):
                        cur_temp = None
                cur_cond = str(obs_props.get("textDescription") or "").strip()

        # Fallback to NWS hourly forecast if station reading is null/missing
        if (cur_temp is None or not cur_cond) and hourly_url:
            hr_data = http_get_json(hourly_url, timeout=6.0, headers=NWS_HEADERS)
            hr_periods = ((hr_data or {}).get("properties") or {}).get("periods")
            if isinstance(hr_periods, list) and hr_periods:
                hp = hr_periods[0]
                is_day_now = bool(hp.get("isDaytime", is_day_now))
                if cur_temp is None and hp.get("temperature") is not None:
                    try:
                        unit_c = str(hp.get("temperatureUnit") or "F").upper() == "C"
                        cur_temp = self._to_target_temp(float(hp["temperature"]), unit_is_c=unit_c)
                    except (TypeError, ValueError):
                        pass
                if not cur_cond:
                    cur_cond = str(hp.get("shortForecast") or "").strip()

        if not cur_cond:
            cur_cond = str(periods[0].get("shortForecast") or "Clear").strip()
        if cur_temp is None and periods[0].get("temperature") is not None:
            try:
                unit_c = str(periods[0].get("temperatureUnit") or "F").upper() == "C"
                cur_temp = self._to_target_temp(float(periods[0]["temperature"]), unit_is_c=unit_c)
            except (TypeError, ValueError):
                pass

        cur_cond = shorten_condition(cur_cond)
        cur_icon = nws_desc_to_icon(cur_cond, is_day=is_day_now)

        # Group NWS 12h periods by local calendar date for 7-day daily range rows
        by_date: Dict[str, Dict[str, Any]] = {}
        ordered_dates: List[str] = []
        for p in periods:
            if not isinstance(p, dict):
                continue
            st = str(p.get("startTime") or "")
            date_key = st[:10]
            if len(date_key) != 10:
                continue
            if date_key not in by_date:
                by_date[date_key] = {
                    "high": None,
                    "low": None,
                    "day_desc": None,
                    "night_desc": None,
                }
                ordered_dates.append(date_key)

            t_raw = p.get("temperature")
            t_val: Optional[float] = None
            if t_raw is not None:
                try:
                    unit_c = str(p.get("temperatureUnit") or "F").upper() == "C"
                    t_val = self._to_target_temp(float(t_raw), unit_is_c=unit_c)
                except (TypeError, ValueError):
                    t_val = None

            bucket = by_date[date_key]
            short_fc = str(p.get("shortForecast") or "")
            if bool(p.get("isDaytime", True)):
                if t_val is not None:
                    bucket["high"] = t_val if bucket["high"] is None else max(bucket["high"], t_val)
                if not bucket["day_desc"]:
                    bucket["day_desc"] = short_fc
            else:
                if t_val is not None:
                    bucket["low"] = t_val if bucket["low"] is None else min(bucket["low"], t_val)
                if not bucket["night_desc"]:
                    bucket["night_desc"] = short_fc

        forecast: List[Dict[str, Any]] = []
        today_str = str(periods[0].get("startTime") or "")[:10]
        prev_low: Optional[float] = None
        for idx, dkey in enumerate(ordered_dates[:7]):
            b = by_date[dkey]
            hi = b["high"]
            lo = b["low"]
            if hi is None and lo is not None:
                hi = max(cur_temp, lo) if (idx == 0 and cur_temp is not None) else lo
            if lo is None and hi is not None:
                lo = min(cur_temp, hi) if (idx == 0 and cur_temp is not None) else (prev_low if prev_low is not None else hi)
            if hi is None or lo is None:
                continue
            if lo > hi:
                lo, hi = hi, lo
            prev_low = lo

            if idx == 0 and dkey == today_str:
                day_lbl = "Today"
            else:
                try:
                    day_lbl = datetime.date.fromisoformat(dkey).strftime("%a")
                except ValueError:
                    day_lbl = dkey

            desc = b["day_desc"] or b["night_desc"] or cur_cond
            d_icon = nws_desc_to_icon(desc, is_day=True)
            forecast.append(
                {
                    "day": day_lbl,
                    "icon": d_icon,
                    "low": round(lo, 1),
                    "high": round(hi, 1),
                }
            )

        display_city = self.city_override or nws_city or ip_city
        return {
            "city": display_city,
            "temp": round(cur_temp, 1) if cur_temp is not None else None,
            "condition": cur_cond,
            "icon": cur_icon,
            "forecast": forecast,
        }

    def _collect_open_meteo(self, city: str, lat: float, lon: float) -> Optional[Dict[str, Any]]:
        url = (
            "https://api.open-meteo.com/v1/forecast"
            f"?latitude={lat:.4f}&longitude={lon:.4f}"
            f"&current=temperature_2m,weather_code,is_day"
            f"&daily=weather_code,temperature_2m_max,temperature_2m_min"
            f"&timezone=auto&forecast_days=7"
            f"&temperature_unit={self.temp_unit}"
        )
        data = http_get_json(url, timeout=6.0)
        current = (data or {}).get("current")
        if not isinstance(current, dict):
            return None

        temp = current.get("temperature_2m")
        code = int(current.get("weather_code", 3))
        is_day = int(current.get("is_day", 1)) == 1
        condition, icon = WMO_CODES.get(code, ("Cloudy", "cloud"))
        if not is_day and icon == "sun":
            icon = "moon"

        forecast: List[Dict[str, Any]] = []
        daily = (data or {}).get("daily")
        if isinstance(daily, dict):
            dates = daily.get("time") or []
            codes = daily.get("weather_code") or []
            mins = daily.get("temperature_2m_min") or []
            maxs = daily.get("temperature_2m_max") or []
            n_days = min(7, len(dates), len(codes), len(mins), len(maxs))
            for i in range(n_days):
                if i == 0:
                    day_lbl = "Today"
                else:
                    try:
                        day_lbl = datetime.date.fromisoformat(str(dates[i])).strftime("%a")
                    except ValueError:
                        day_lbl = str(dates[i])
                _, d_icon = WMO_CODES.get(int(codes[i]), ("Cloudy", "cloud"))
                forecast.append(
                    {
                        "day": day_lbl,
                        "icon": d_icon,
                        "low": float(mins[i]),
                        "high": float(maxs[i]),
                    }
                )

        return {
            "city": city,
            "temp": float(temp) if temp is not None else None,
            "condition": condition,
            "icon": icon,
            "forecast": forecast,
        }

    def collect_alerts(self, now: float) -> List[Dict[str, Any]]:
        if self.provider != "nws":
            return []
        geo = self._resolve_geo(now)
        if not geo:
            return list(self.last_weather.get("alerts") or [])

        _, lat, lon = geo
        url = f"https://api.weather.gov/alerts/active?point={lat:.4f},{lon:.4f}"
        data = http_get_json(url, timeout=6.0, headers=NWS_HEADERS)
        if data is None:
            return list(self.last_weather.get("alerts") or [])
        return parse_and_sort_nws_alerts(data, clock_24h=self.clock_24h)

    def collect(self, now: float) -> Dict[str, Any]:
        geo = self._resolve_geo(now)
        if not geo:
            return self.last_weather

        city, lat, lon = geo
        result: Optional[Dict[str, Any]] = None
        if self.provider == "nws":
            result = self._collect_nws(now, city, lat, lon)
        if result is None:
            result = self._collect_open_meteo(city, lat, lon)
        if result is not None:
            self.last_weather = result
        return self.last_weather


def write_state_atomic(state_dir: Path, state: Dict[str, Any]) -> None:
    state_dir.mkdir(parents=True, exist_ok=True)
    tmp_path = state_dir / "state.lua.tmp"
    final_path = state_dir / "state.lua"
    content = "-- Auto-generated by collector.py; do not edit.\nreturn " + to_lua(state) + "\n"
    tmp_path.write_text(content, encoding="utf-8")
    os.replace(tmp_path, final_path)


def conky_alive(conky_pid: Optional[int]) -> bool:
    if not conky_pid:
        return True
    return os.path.exists(f"/proc/{conky_pid}")


def _detect_primary_resolution_kscreen() -> Optional[Tuple[int, int]]:
    if not shutil.which("kscreen-doctor"):
        return None
    rc, out = run_cmd(["kscreen-doctor", "-o"], timeout=2.0)
    if rc != 0 or not out:
        return None
    clean = re.sub(r"\x1b\[[0-9;]*m", "", out)
    best: Optional[Tuple[int, Tuple[int, int]]] = None
    cur_enabled = False
    cur_connected = False
    cur_prio = 999
    cur_res: Optional[Tuple[int, int]] = None

    def flush() -> None:
        nonlocal best
        if cur_enabled and cur_connected and cur_res:
            w, h = cur_res
            if w > 200 and h > 200:
                if best is None or cur_prio < best[0]:
                    best = (cur_prio, (w, h))

    for raw_line in clean.splitlines():
        line = raw_line.strip()
        if line.startswith("Output:"):
            flush()
            cur_enabled = False
            cur_connected = False
            cur_prio = 999
            cur_res = None
            continue
        if line == "enabled":
            cur_enabled = True
        elif line == "connected":
            cur_connected = True
        elif line.startswith("priority"):
            m_p = re.search(r"priority\s+(\d+)", line)
            if m_p:
                cur_prio = int(m_p.group(1))
        elif line.startswith("Geometry:"):
            m_g = re.search(r"(\d+)x(\d+)", line)
            if m_g:
                cur_res = (int(m_g.group(1)), int(m_g.group(2)))
    flush()
    return best[1] if best else None


def _detect_primary_resolution_cosmic() -> Optional[Tuple[int, int]]:
    if not shutil.which("cosmic-randr"):
        return None
    rc, out = run_cmd(["cosmic-randr", "list"], timeout=2.0)
    if rc != 0 or not out:
        return None
    clean = re.sub(r"\x1b\[[0-9;]*m", "", out)
    best: Optional[Tuple[int, Tuple[int, int]]] = None
    cur_enabled = False
    cur_pos: Optional[Tuple[int, int]] = None
    cur_scale = 1.0
    cur_transform = "normal"
    cur_xwl_primary = False
    cur_res: Optional[Tuple[int, int]] = None

    def flush() -> None:
        nonlocal best
        if cur_enabled and cur_res:
            w, h = cur_res
            if w > 200 and h > 200:
                if "90" in cur_transform or "270" in cur_transform:
                    w, h = h, w
                sc = cur_scale if cur_scale > 0 else 1.0
                log_res = (int(round(w / sc)), int(round(h / sc)))
                if cur_xwl_primary:
                    rank = 0
                elif cur_pos == (0, 0):
                    rank = 1
                else:
                    rank = 2
                if best is None or rank < best[0]:
                    best = (rank, log_res)

    for raw_line in clean.splitlines():
        line = raw_line.strip()
        if not line:
            continue
        m_hdr = re.match(r"^(\S+)\s+\((enabled|disabled)\)", line)
        if m_hdr:
            flush()
            cur_enabled = m_hdr.group(2) == "enabled"
            cur_pos = None
            cur_scale = 1.0
            cur_transform = "normal"
            cur_xwl_primary = False
            cur_res = None
            continue
        m_pos = re.match(r"^Position:\s*(-?\d+)\s*,\s*(-?\d+)", line)
        if m_pos:
            cur_pos = (int(m_pos.group(1)), int(m_pos.group(2)))
            continue
        m_sc = re.match(r"^Scale:\s*([0-9.]+)(%?)", line)
        if m_sc:
            val = float(m_sc.group(1))
            cur_scale = (val / 100.0) if (m_sc.group(2) == "%" or val > 10.0) else val
            continue
        m_tr = re.match(r"^Transform:\s*(\S+)", line)
        if m_tr:
            cur_transform = m_tr.group(1).lower()
            continue
        m_xp = re.match(r"^Xwayland primary:\s*(true|false)", line, re.I)
        if m_xp:
            cur_xwl_primary = m_xp.group(1).lower() == "true"
            continue
        m_mode = re.search(r"\b(\d+)x(\d+)\s+@.*\(current\)", line)
        if m_mode:
            cur_res = (int(m_mode.group(1)), int(m_mode.group(2)))
    flush()
    return best[1] if best else None


def detect_primary_resolution() -> Optional[Tuple[int, int]]:
    desktop = os.environ.get("XDG_CURRENT_DESKTOP", "").lower()
    if "kde" in desktop or "plasma" in desktop or os.environ.get("KDE_FULL_SESSION", "").lower() == "true":
        res = _detect_primary_resolution_kscreen()
        if res is not None:
            return res
    if "cosmic" in desktop:
        res = _detect_primary_resolution_cosmic()
        if res is not None:
            return res

    rc, out = run_cmd(["xrandr", "--current"], timeout=1.5)
    if rc != 0 or not out:
        return _detect_primary_resolution_kscreen()
    fallback: Optional[Tuple[int, int]] = None
    for line in out.splitlines():
        if " connected " not in line:
            continue
        m = re.search(r"\b(\d+)x(\d+)\+\d+\+\d+", line)
        if not m:
            continue
        w, h = int(m.group(1)), int(m.group(2))
        if w <= 200 or h <= 200:
            continue
        if " primary " in line:
            return (w, h)
        if fallback is None:
            fallback = (w, h)
    return fallback


def main() -> int:
    parser = argparse.ArgumentParser(description="Conky Rainmeter-esque Sidebar collector")
    parser.add_argument("--state-dir", default="/tmp/conky-rainmeteresque-sidebar")
    parser.add_argument("--conky-pid", type=int, default=0)
    parser.add_argument("--temp-unit", default="fahrenheit")
    parser.add_argument("--clock-format", choices=("24h", "12h"), default="24h")
    parser.add_argument("--weather-provider", default="nws")
    parser.add_argument("--weather-city", default="")
    parser.add_argument("--ping-host", default="1.1.1.1")
    parser.add_argument("--max-drives", type=int, default=4)
    parser.add_argument("--extra-mounts", default="")
    parser.add_argument("--start-script", default="")
    parser.add_argument("--initial-height", type=int, default=0)
    parser.add_argument("--auto-theme", action="store_true")
    parser.add_argument("--auto-font", action="store_true")
    parser.add_argument("--sync-dock", action="store_true")
    parser.add_argument("--sync-kde-panel", action="store_true")
    parser.add_argument("--sync-cosmic-panel", action="store_true")
    parser.add_argument("--once", action="store_true")
    args = parser.parse_args()

    extra_mounts = [m.strip() for m in args.extra_mounts.split(",") if m.strip()]

    state_dir = Path(args.state_dir)
    state_dir.mkdir(parents=True, exist_ok=True)

    running = True

    def handle_sig(_signum: int, _frame: Any) -> None:
        nonlocal running
        running = False

    signal.signal(signal.SIGTERM, handle_sig)
    signal.signal(signal.SIGINT, handle_sig)

    media_col = MediaCollector(state_dir)
    wx_col = WeatherCollector(
        args.temp_unit,
        args.weather_city,
        args.weather_provider,
        clock_24h=(args.clock_format != "12h"),
    )
    sys_static = collect_sysinfo_static()

    last_10s = 0.0
    last_5m = 0.0
    last_15m = 0.0
    last_res_check = 0.0
    theme_mod = None
    last_theme_sig = ""
    baseline_font: Optional[str] = None
    if (args.auto_theme or args.auto_font) and not args.once:
        try:
            import importlib.util as _ilu
            _tp = Path(__file__).resolve().parent / "detect-theme.py"
            if _tp.is_file():
                _sp = _ilu.spec_from_file_location("detect_theme", str(_tp))
                if _sp and _sp.loader:
                    _tm = _ilu.module_from_spec(_sp)
                    _sp.loader.exec_module(_tm)
                    theme_mod = _tm
                    last_theme_sig = theme_mod.get_watch_signature()
                    if args.auto_font:
                        baseline_font = theme_mod.detect_system_font()
        except Exception:
            theme_mod = None
    baseline_res: Optional[Tuple[int, int]] = (
        detect_primary_resolution() if (args.start_script and not args.once) else None
    )
    pending_res: Optional[Tuple[int, int]] = None
    external_ipv4 = "--"
    external_ipv6 = "--"
    disks: List[Dict[str, Any]] = []
    iface: Optional[str] = None
    local_ipv4 = "--"
    local_ipv6 = "--"
    ping_str = "--"
    trash_str = "Empty"
    updates_count = 0
    updates_text = "0 updates pending."
    alerts: List[Dict[str, Any]] = []
    weather: Dict[str, Any] = wx_col.last_weather

    while running:
        if not conky_alive(args.conky_pid or None):
            break

        now = time.monotonic()

        # 1s cadence: volume + MPRIS media
        volume = collect_volume()
        media = media_col.collect()

        # 10s cadence: disks, local IPv4/IPv6, ping, trash
        if now - last_10s >= 10.0 or last_10s == 0.0:
            last_10s = now
            disks = collect_disks(args.max_drives, extra_mounts)
            iface, local_ipv4, local_ipv6 = collect_local_net()
            ping_str = collect_ping(args.ping_host)
            trash_str = collect_trash_size()

        # 15m cadence: external IPv4/IPv6, weather + forecast, pending updates
        if now - last_15m >= 900.0 or last_15m == 0.0:
            last_15m = now
            ext4 = http_get_text("https://api.ipify.org", timeout=4.0)
            if ext4 and len(ext4) <= 45 and ":" not in ext4:
                external_ipv4 = ext4
            ext6 = http_get_text("https://api6.ipify.org", timeout=4.0)
            if not (ext6 and ":" in ext6):
                ext6 = http_get_text("https://v6.ident.me", timeout=4.0)
            if ext6 and ":" in ext6 and len(ext6) <= 45:
                external_ipv6 = ext6
            weather = wx_col.collect(now)
            updates_count, updates_text = collect_updates()

        # 5m cadence: active NWS weather advisories/warnings
        if now - last_5m >= 300.0 or last_5m == 0.0:
            last_5m = now
            alerts = wx_col.collect_alerts(now)

        weather_out = dict(weather)
        weather_out["alerts"] = alerts

        state = {
            "updated_at": int(time.time()),
            "sysinfo": {
                "hostname": sys_static["hostname"],
                "os": sys_static["os"],
                "kernel": sys_static["kernel"],
                "updates": updates_count,
                "updates_text": updates_text,
            },
            "disks": disks,
            "net": {
                "iface": iface or "",
                "local_ip": local_ipv4,
                "local_ipv4": local_ipv4,
                "local_ipv6": local_ipv6,
                "external_ip": external_ipv4,
                "external_ipv4": external_ipv4,
                "external_ipv6": external_ipv6,
                "ping": ping_str,
            },
            "media": media,
            "weather": weather_out,
            "trash": {"size_text": trash_str},
            "volume": volume,
        }

        write_state_atomic(state_dir, state)

        if args.once:
            break

        if (args.start_script or theme_mod is not None) and (now - last_res_check >= 3.0):
            last_res_check = now
            if theme_mod is not None:
                try:
                    cur_sig = theme_mod.get_watch_signature()
                    if cur_sig != last_theme_sig:
                        if args.auto_theme:
                            theme_mod.detect_and_write(
                                state_dir,
                                sync_dock=args.sync_dock,
                                sync_kde=args.sync_kde_panel,
                                sync_cosmic=args.sync_cosmic_panel,
                                auto_font=args.auto_font,
                            )
                        elif args.auto_font:
                            theme_mod.write_fonts_conf(state_dir, theme_mod.detect_system_font())
                        last_theme_sig = theme_mod.get_watch_signature()
                        if args.auto_font and args.start_script:
                            cur_font = theme_mod.detect_system_font()
                            if baseline_font and cur_font != baseline_font:
                                try:
                                    child_env = os.environ.copy()
                                    child_env.pop("CONKY_SIDEBAR_HEIGHT", None)
                                    child_env.pop("CONKY_XINERAMA_HEAD", None)
                                    child_env.pop("CONKY_GAP_X", None)
                                    child_env.pop("CONKY_GAP_Y", None)
                                    child_env.pop("CONKY_WAYLAND_OUTPUT", None)
                                    subprocess.Popen(
                                        [args.start_script, "--fast"],
                                        env=child_env,
                                        start_new_session=True,
                                        stdin=subprocess.DEVNULL,
                                        stdout=subprocess.DEVNULL,
                                        stderr=subprocess.DEVNULL,
                                    )
                                except Exception:
                                    pass
                                return 0
                except Exception:
                    pass
            if args.start_script:
                cur_res = detect_primary_resolution()
                if cur_res is not None:
                    if baseline_res is None:
                        baseline_res = cur_res
                    elif cur_res != baseline_res:
                        if pending_res == cur_res:
                            try:
                                child_env = os.environ.copy()
                                child_env.pop("CONKY_SIDEBAR_HEIGHT", None)
                                child_env.pop("CONKY_XINERAMA_HEAD", None)
                                child_env.pop("CONKY_GAP_X", None)
                                child_env.pop("CONKY_GAP_Y", None)
                                child_env.pop("CONKY_WAYLAND_OUTPUT", None)
                                subprocess.Popen(
                                    [args.start_script, "--fast"],
                                    env=child_env,
                                    start_new_session=True,
                                    stdin=subprocess.DEVNULL,
                                    stdout=subprocess.DEVNULL,
                                    stderr=subprocess.DEVNULL,
                                )
                            except Exception:
                                pass
                            return 0
                        pending_res = cur_res
                    else:
                        pending_res = None

        time.sleep(1.0)

    return 0


if __name__ == "__main__":
    sys.exit(main())
