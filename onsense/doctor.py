"""onsense doctor — diagnose install/connection problems in one pass.

Checks: Python · uv/uvx · dependencies (mcp/httpx/cryptography/zeroconf) · Claude CLI and onsense registration ·
      mDNS phone discovery · phone HTTP reachability (/shot.jpg, token) · (Windows) firewall guidance.
Reports each item as ✅/⚠️/❌ + next action. Exit code 1 if any ❌ is present.
"""
import importlib
import os
import platform
import shutil
import subprocess
import sys

# Windows: 콘솔 없는 프로세스에서 powershell/netsh 를 띄울 때 빈 콘솔 창 억제.
_NOWIN = {"creationflags": subprocess.CREATE_NO_WINDOW} if os.name == "nt" else {}

from . import __version__, PAIR_PORT, PHONE_PORT, PROTO, auth

OK, WARN, FAIL = "✅", "⚠️ ", "❌"


class Report:
    def __init__(self):
        self.failed = False

    def line(self, mark, title, detail="", hint=""):
        msg = f"{mark} {title}"
        if detail:
            msg += f" — {detail}"
        print(msg)
        if hint:
            print(f"     → {hint}")
        if mark == FAIL:
            self.failed = True


def _which(name):
    return shutil.which(name)


def _try_import(mod):
    try:
        m = __import__(mod)
        return getattr(m, "__version__", "?")
    except Exception:
        return None


def check_python(r: Report):
    v = sys.version_info
    ver = f"{v.major}.{v.minor}.{v.micro}"
    if v >= (3, 10):
        r.line(OK, "Python", ver)
    else:
        r.line(FAIL, "Python", ver, "Python 3.10 or newer is required.")


def check_uv(r: Report):
    # uvx is 'recommended', not 'required' — without it, pair auto-registers with the current Python
    # (python -m onsense) instead (pip/pipx install path). So a missing uvx is a WARN, not a FAIL.
    if platform.system() == "Windows":
        install = 'powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"'
    else:
        install = "curl -LsSf https://astral.sh/uv/install.sh | sh"
    for name in ("uv", "uvx"):
        p = _which(name)
        if p:
            r.line(OK, name, p)
        else:
            r.line(WARN, name, "not found",
                   f"recommended install: {install}  | or without uvx: pipx install onsense (or pip install onsense) then 'onsense pair'")


def _dist_version(mod: str) -> str:
    """Installed distribution version — __version__ attributes are often missing (reported as '?')."""
    try:
        from importlib.metadata import version as _v
        return _v(mod)
    except Exception:
        return _try_import(mod) or "?"


def check_deps(r: Report):
    for mod, hard in (("mcp", True), ("httpx", True), ("cryptography", True),
                      ("zeroconf", False), ("qrcode", False)):
        ver = _try_import(mod)
        if ver:
            r.line(OK, f"dependency {mod}", _dist_version(mod))
        elif hard:
            r.line(FAIL, f"dependency {mod}", "not installed", "It is installed automatically when run via uvx.")
        else:
            r.line(WARN, f"dependency {mod}", "not installed (optional)",
                   "zeroconf=auto-recovery on IP change, qrcode=pairing QR. Installed automatically when using uvx.")


def check_mcp_api(r: Report):
    """The symbols serve actually imports must exist — presence of the package is NOT enough.

    Real incident (2026-07): mcp 2.0.0 removed `mcp.server.fastmcp`, so every fresh install
    died at import while doctor still reported '✅ dependency mcp' and 'Core checks passed'.
    """
    ver = _dist_version("mcp")
    try:
        from mcp.server.fastmcp import FastMCP, Image  # noqa: F401
    except Exception as e:
        r.line(FAIL, "mcp API (mcp.server.fastmcp)", f"unusable with mcp {ver}: {type(e).__name__}: {e}",
               "onsense requires mcp<2 (fastmcp was removed in mcp 2.0). "
               "Reinstall a compatible version: uvx --with 'mcp<2' --from onsense onsense pair "
               "(or `pip install 'mcp<2'` for a pip/pipx install), then run doctor again.")
        return
    r.line(OK, "mcp API (mcp.server.fastmcp)", f"importable (mcp {ver})")


def check_serve_importable(r: Report):
    """Definitive 'will serve start?' check — imports the actual server module.

    Any fatal import error (dependency ABI break, syntax error, missing module) surfaces here
    as ❌ instead of silently turning into 'MCP server failed to connect' inside the AI client.
    """
    try:
        # import_module (not a plain import) so this stays a real, patchable runtime check.
        importlib.import_module("onsense.server")
    except Exception as e:
        r.line(FAIL, "serve importable", f"{type(e).__name__}: {e}",
               "`onsense serve` cannot start, so the AI client will show 'Failed to connect'. "
               "Fix the error above (most often a dependency version), then run doctor again.")
        return False
    r.line(OK, "serve importable", "onsense.server loads")
    return True


def check_duplicate_installs(r: Report):
    """Another onsense on the same machine shadowing this one.

    Real incident (2026-07): a pip-installed onsense 0.1.0 in pyenv shadowed the uvx 0.3.17,
    so scripts signed requests with the pre-HKDF algorithm and the phone answered 401 —
    which reads exactly like 'wrong token', sending users into an endless re-pairing loop.
    """
    found = []
    try:
        from importlib.metadata import distributions
        for d in distributions():
            try:
                if (d.metadata["Name"] or "").lower() != "onsense":
                    continue
            except Exception:
                continue
            loc = getattr(d, "_path", None)
            found.append((d.version, str(loc) if loc else "?"))
    except Exception:
        pass
    # Also probe the ambient interpreters on PATH — the shadowing copy usually lives in a DIFFERENT
    # environment (pyenv/system python) that importlib.metadata here cannot see.
    seen_paths = set()
    for py in ("python3", "python"):
        exe = _which(py)
        if not exe or exe in seen_paths:
            continue
        seen_paths.add(exe)
        try:
            # cwd=temp so the current directory (a source checkout when run from the repo) is not
            # mistaken for an installed copy — that would report a phantom '0.0.0+dev' duplicate.
            import tempfile
            p = subprocess.run(
                [exe, "-c", "import onsense;print(onsense.__version__);print(onsense.__file__)"],
                capture_output=True, text=True, timeout=20, cwd=tempfile.gettempdir(), **_NOWIN)
        except Exception:
            continue
        out = (p.stdout or "").strip().splitlines()
        if p.returncode == 0 and len(out) >= 2 and out[0] != __version__:
            found.append((out[0], out[1]))

    # A source checkout reports 0.0.0+dev (no metadata) — that is a working tree, not a rival install.
    others = sorted({f for f in found if f[0] != __version__ and not f[0].startswith("0.0.0+dev")})
    if not others:
        r.line(OK, "onsense installs", f"single version in this environment (v{__version__})")
        return
    detail = ", ".join(f"v{v} at {p}" for v, p in others)
    r.line(WARN, "onsense installs", f"other version(s) visible: {detail}",
           "A different onsense earlier on sys.path/PATH can sign requests with an older "
           "algorithm and cause 401s that re-pairing will never fix. "
           "Remove the stale one, e.g. `pip uninstall onsense` in that environment.")


def check_claude(r: Report):
    cli = _which("claude")
    if not cli:
        r.line(WARN, "Claude CLI", "not found",
               "Installing Claude Code enables auto-registration (pair) of onsense. The server itself works without it.")
        return
    r.line(OK, "Claude CLI", cli)
    try:
        v = subprocess.run([cli, "mcp", "get", "onsense"],
                           capture_output=True, text=True, encoding="utf-8",
                           errors="replace", timeout=20)
        out = (v.stdout or "") + (v.stderr or "")
        if v.returncode == 0 and "onsense" in out:
            # A registration can silently die when its command path vanishes (e.g. the repo/venv the
            # entry pointed to was moved or renamed) — verify the registered executable actually exists.
            cmd = ""
            for ln in out.splitlines():
                if ln.strip().lower().startswith("command:"):
                    cmd = ln.split(":", 1)[1].strip()
                    break
            if cmd and not (shutil.which(cmd) or os.path.exists(cmd)):
                r.line(WARN, "onsense MCP registration", f"registered but command not executable: {cmd}",
                       "The registered path no longer exists (moved venv/repo?). "
                       "Re-register: claude mcp remove onsense -s user && uvx onsense pair")
            else:
                r.line(OK, "onsense MCP registration", "registered" + (f" ({cmd})" if cmd else ""))
            # The client reports whether the registered server actually starts. A registration that
            # never connects is invisible otherwise — the user just sees 'no onsense tools'.
            if "Failed to connect" in out:
                r.line(FAIL, "onsense MCP connection", "registered but the client cannot start it",
                       "Check the 'serve importable' / 'mcp API' results above — they show why. "
                       "After fixing, re-register with `uvx onsense pair`.")
            # A token baked into the registration environment outlives every re-pairing.
            if "PHONE_TOKEN" in out:
                r.line(WARN, "onsense MCP registration", "a PHONE_TOKEN is baked into the registration env",
                       "pair.json is the source of truth; a stale registered token confuses debugging. "
                       "Re-register without it: claude mcp remove onsense -s user && uvx onsense pair")
        else:
            r.line(WARN, "onsense MCP registration", "not registered",
                   "Pairing with the phone via uvx onsense pair registers it automatically.")
    except Exception as e:
        r.line(WARN, "onsense MCP registration", f"check failed: {e}")


def check_slash_command(r: Report):
    """Whether the /onsense slash-command file (~/.claude/commands/onsense.md) is installed."""
    path = os.path.join(os.path.expanduser("~"), ".claude", "commands", "onsense.md")
    if os.path.exists(path):
        r.line(OK, "/onsense slash command", path)
    else:
        r.line(WARN, "/onsense slash command", "not installed",
               "Running uvx onsense pair again installs it automatically (MCP registration alone doesn't create the slash command).")


def discover(r: Report):
    """Discover the phone via mDNS. Returns a list of reachable bases."""
    try:
        from .server import discover_bases
    except Exception as e:
        # Do NOT report a fatal server-import failure as a benign 'mDNS unavailable' warning —
        # that mis-attribution hid a completely broken install (2026-07 mcp 2.0 incident).
        # check_serve_importable() already reported the real cause as ❌; stay quiet-but-honest here.
        r.line(WARN, "mDNS phone discovery", "skipped — onsense.server could not be imported",
               f"Fix the 'serve importable' failure above first ({type(e).__name__}).")
        return []
    bases = discover_bases(timeout=4.0)
    if bases:
        r.line(OK, "mDNS phone discovery", ", ".join(bases))
    else:
        r.line(WARN, "mDNS phone discovery", "not found",
               "Check that the phone onSense app is [Started]/sharing and on the same Wi-Fi. "
               "(Some routers block mDNS — you can specify --base directly)")
    return bases


def check_reach(r: Report, bases, base_arg, token):
    targets = []
    if base_arg:
        targets.append(base_arg)
    targets += [b for b in bases if b not in targets]
    if not targets:
        r.line(WARN, "phone HTTP reach", "no target address",
               f"You can retry by specifying --base http://<phone-IP>:{PHONE_PORT} directly.")
        return
    try:
        import httpx
    except Exception:
        r.line(WARN, "phone HTTP reach", "skipped (httpx not installed)")
        return
    for base in targets:
        url = f"{base}/shot.jpg"
        headers = auth.sign(token, "GET", "/shot.jpg") if token else {}  # A fresh signature for each base
        try:
            resp = httpx.get(url, headers=headers,
                             timeout=httpx.Timeout(5.0, connect=2.0))
            if resp.status_code == 200 and resp.content:
                r.line(OK, "phone HTTP reach", f"{base} (200, {len(resp.content)} bytes)")
                _report_phone_version(r, base)
                return
            if resp.status_code in (401, 403):
                # The phone tells us WHICH verification step failed (reason category, no secrets).
                # 'sig_mismatch' with a correct token means a different signing algorithm — i.e. a
                # stale/shadowing onsense install — and re-pairing will never fix that.
                reason = ""
                try:
                    reason = (resp.json() or {}).get("reason", "")
                except Exception:
                    pass
                hints = {
                    "sig_mismatch": "The signature does not match. If you just re-paired and it still fails, "
                                    "another onsense version is signing the request (see 'onsense installs' above) "
                                    "or the phone holds a different token — re-pair once, then remove stale installs.",
                    "ts_window": "The phone and PC clocks differ by more than 5 minutes. Fix the system time on both.",
                    "bad_enc": "Protocol version mismatch between the app and this package. Update both to the latest.",
                    "replay": "The request was rejected as a replay. Retry once.",
                }
                base_hint = ("Token/signature mismatch. If you just re-paired, an already-running MCP process may "
                             "still hold the old token — restart the AI client and retry.")
                r.line(FAIL, "phone HTTP reach",
                       f"{base} ({resp.status_code} auth failure{', reason=' + reason if reason else ''})",
                       hints.get(reason.split()[0] if reason else "", base_hint))
                return
            r.line(WARN, "phone HTTP reach", f"{base} (HTTP {resp.status_code})")
        except Exception as e:
            r.line(WARN, "phone HTTP reach", f"{base} failed: {type(e).__name__}")
    r.line(FAIL, "phone HTTP reach", "all addresses failed",
           "Check the phone's [Started] state, same Wi-Fi, and firewall, then retry.")


def _report_phone_version(r: Report, base: str):
    """Also report the phone app version (/version, no token needed) — shown alongside the mcp version to avoid debugging confusion."""
    try:
        import httpx
        resp = httpx.get(f"{base}/version", timeout=httpx.Timeout(3.0, connect=2.0))
        if resp.status_code == 200:
            j = resp.json()
            r.line(OK, "phone app version",
                   f"onSense {j.get('versionName', '?')} (code {j.get('versionCode', '?')})")
            # Wire-protocol skew: versionName alone cannot tell whether the two sides can talk.
            # Apps older than the proto field simply omit it — treat that as 'unknown', not a failure.
            proto = j.get("proto")
            if proto is None:
                r.line(WARN, "wire protocol", f"phone does not report proto (PC proto {PROTO})",
                       "Update the phone app to the latest version so version skew can be detected.")
            elif int(proto) != PROTO:
                r.line(FAIL, "wire protocol", f"phone proto {proto} ≠ PC proto {PROTO}",
                       "The app and this package speak different wire protocols; requests will fail auth. "
                       "Update both to the latest version (Play Store app + uvx onsense).")
            else:
                r.line(OK, "wire protocol", f"proto {PROTO} on both sides")
    except Exception:
        pass  # Older apps don't support /version — ignore


def check_clip_daemon(r: Report):
    """Check clip daemon presence plus version/token identity."""
    from . import clip
    info = clip._health()
    if info is None:
        r.line(WARN, "clip daemon", "not running (8770)",
               "Run `onsense clip` (or it auto-starts when serve starts) to make the phone↔PC clipboard work.")
        return
    if info.get("app") != "onsense-clip":
        r.line(FAIL, "clip daemon", "port 8770 is held by another process",
               "Kill the process holding the port, then run `onsense clip`.")
        return
    ver = info.get("version") or "old version (0.1.x)"
    if info.get("version") != __version__:
        if clip.is_newer_version(info.get("version"), __version__):
            r.line(WARN, "clip daemon", f"daemon v{ver} is newer than installed v{__version__}",
                   "Update the installed onsense package. Older clients will not downgrade the newer daemon.")
        else:
            r.line(WARN, "clip daemon", f"version mismatch: daemon {ver} ≠ installed v{__version__}",
                   "Running `uvx onsense clip` replaces the older daemon with the installed version.")
        return
    expected_fp = clip.token_fp()
    running_fp = info.get("token_fp")
    if running_fp != expected_fp:
        detail = ("fingerprint unavailable (old daemon)"
                  if running_fp is None
                  else f"token mismatch: daemon {running_fp or '-'} ≠ paired {expected_fp or '-'}")
        r.line(FAIL, "clip daemon", f"v{ver} · {detail}",
               "Run `uvx onsense clip` (or restart the AI client). It will replace the stale daemon automatically.")
        return
    r.line(OK, "clip daemon", f"v{ver} · token={running_fp or '-'} · "
           f"pull={'ON' if info.get('allow_pull') else 'OFF'} · "
           f"remote_settings={'ON' if info.get('allow_remote_settings') else 'OFF'}")


def check_firewall(r: Report):
    if platform.system() != "Windows":
        return
    # pair auto-falls back to the next free port if PAIR_PORT is busy (up to 10 tries — see
    # pair._bind_pair_server), so the firewall rule needs to cover the whole range, not just PAIR_PORT.
    port_hi = PAIR_PORT + 9
    netsh_cmd = (f"netsh advfirewall firewall add rule name=onsense-pair "
                 f"dir=in action=allow protocol=TCP localport={PAIR_PORT}-{port_hi} profile=private")

    # ① Is the onsense-pair rule present? The first-run popup allowance is program-path-scoped and
    # uvx's ephemeral python.exe paths silently invalidate it — only the port-scoped rule is durable.
    try:
        q = subprocess.run(["netsh", "advfirewall", "firewall", "show", "rule",
                            "name=onsense-pair"],
                           capture_output=True, text=True, encoding="utf-8",
                           errors="replace", timeout=15, **_NOWIN)
        if q.returncode == 0 and "onsense-pair" in (q.stdout or ""):
            r.line(OK, "Windows firewall rule", "onsense-pair rule present")
        else:
            r.line(WARN, "Windows firewall rule", "onsense-pair rule not found",
                   "QR pairing needs inbound TCP on Private networks. In an admin shell: "
                   f"{netsh_cmd}  | or without touching the firewall, use the phone app's "
                   "[PC install helper] instead.")
    except Exception as e:
        r.line(WARN, "Windows firewall rule", f"check failed: {e}", f"If pairing fails: {netsh_cmd}")

    # ② Network profile — 'Public' blocks inbound regardless of the rule above (rule is Private-scoped).
    try:
        p = subprocess.run(["powershell", "-NoProfile", "-Command",
                            "(Get-NetConnectionProfile | Select-Object -ExpandProperty NetworkCategory) -join ','"],
                           capture_output=True, text=True, encoding="utf-8",
                           errors="replace", timeout=20, **_NOWIN)
        cats = (p.stdout or "").strip()
        if p.returncode == 0 and cats:
            if "Public" in cats:
                r.line(WARN, "Windows network profile", cats,
                       "A 'Public' profile blocks inbound connections. If this Wi-Fi is trusted: "
                       'Set-NetConnectionProfile -InterfaceAlias "Wi-Fi" -NetworkCategory Private')
            else:
                r.line(OK, "Windows network profile", cats)
        else:
            r.line(WARN, "Windows network profile", "could not determine",
                   "Check with Get-NetConnectionProfile — 'Public' blocks QR pairing inbound.")
    except Exception as e:
        r.line(WARN, "Windows network profile", f"check failed: {e}")


def main(args) -> int:
    print(f"=== onsense doctor (mcp v{__version__}) ===\n")
    r = Report()
    check_python(r)
    check_uv(r)
    check_deps(r)
    check_mcp_api(r)
    check_serve_importable(r)
    check_duplicate_installs(r)
    check_claude(r)
    check_slash_command(r)
    print()
    bases = discover(r)
    # Priority: explicit --token/--base arg > pair.json > env. pair.json must beat env so doctor
    # diagnoses with the SAME token the daemons use — a stale exported PHONE_TOKEN otherwise makes
    # doctor mis-report "token mismatch" against a perfectly healthy pairing.
    token = getattr(args, "token", None)
    base_arg = getattr(args, "base", None)
    if not token or not base_arg:
        try:
            import json
            from . import clip
            with open(clip.config_path(), encoding="utf-8") as f:
                pj = json.load(f) or {}
            token = token or pj.get("token")
            base_arg = base_arg or pj.get("base")
        except Exception:
            pass
    token = token or os.environ.get("PHONE_TOKEN")
    base_arg = base_arg or os.environ.get("PHONE_BASE")
    check_reach(r, bases, base_arg, token)
    check_clip_daemon(r)
    check_firewall(r)
    print()
    if r.failed:
        print(f"{FAIL} Some checks failed — follow the → guidance above and run again.")
        return 1
    print(f"{OK} Core checks passed. (⚠️ items can be ignored depending on your situation)")
    return 0
