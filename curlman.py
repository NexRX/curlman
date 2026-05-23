#!.venv/bin/python curlman.py
"""curlman — a pretty TUI wrapper around curl with HTTP/3 support."""

import argparse
import json
import os
import shlex
import subprocess
import time
from pathlib import Path
from textwrap import dedent

from textual import on, work
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, VerticalScroll
from textual.widgets import (
    Button,
    Footer,
    Header,
    Input,
    Label,
    LoadingIndicator,
    Select,
    Static,
    Switch,
    TabbedContent,
    TabPane,
    TextArea,
)


WRITE_OUT_FORMAT = json.dumps(
    {
        "http_code": "%{http_code}",
        "http_version": "%{http_version}",
        "scheme": "%{scheme}",
        "remote_ip": "%{remote_ip}",
        "remote_port": "%{remote_port}",
        "local_ip": "%{local_ip}",
        "local_port": "%{local_port}",
        "time_namelookup": "%{time_namelookup}",
        "time_connect": "%{time_connect}",
        "time_appconnect": "%{time_appconnect}",
        "time_pretransfer": "%{time_pretransfer}",
        "time_starttransfer": "%{time_starttransfer}",
        "time_total": "%{time_total}",
        "time_redirect": "%{time_redirect}",
        "size_download": "%{size_download}",
        "size_upload": "%{size_upload}",
        "size_header": "%{size_header}",
        "size_request": "%{size_request}",
        "speed_download": "%{speed_download}",
        "speed_upload": "%{speed_upload}",
        "ssl_verify_result": "%{ssl_verify_result}",
        "content_type": "%{content_type}",
        "num_redirects": "%{num_redirects}",
        "url_effective": "%{url_effective}",
    }
)

CSS = dedent("""\
    Screen {
        background: $surface;
    }

    #url-bar {
        height: 3;
        dock: top;
        padding: 0 1;
    }

    #method-select {
        width: 12;
    }

    #url-input {
        width: 1fr;
    }

    #body-tab {
        height: 1fr;
    }

    #body-tab TextArea {
        height: 1fr;
    }

    #body-toolbar {
        height: 1;
        align: right middle;
        padding: 0 1;
    }

    #clear-body-btn {
        width: 10;
        min-width: 10;
        height: 1;
        min-height: 1;
        padding: 0 1;
        margin: 0;
        border: none;
    }

    #send-btn {
        width: 10;
        min-width: 10;
    }

    #h3-row {
        height: 3;
        padding: 0 1;
        align: left middle;
    }

    #h3-row Label {
        padding: 0 1;
    }

    #h3-row Switch {
        width: auto;
    }

    #h3-only-label {
        margin-left: 2;
    }

    #insecure-label {
        margin-left: 2;
    }

    #request-pane {
        height: 1fr;
        border: solid $primary;
        margin: 0 1;
    }

    #request-pane TextArea {
        height: 1fr;
    }

    #response-area {
        height: 1fr;
        margin: 0 1;
        border: solid $accent;
    }

    #status-bar {
        height: 3;
        dock: bottom;
        padding: 0 1;
        background: $surface-darken-1;
    }

    #status-bar Label {
        width: 1fr;
    }

    .meta-panel {
        padding: 1 2;
    }

    .meta-panel Static {
        margin-bottom: 1;
    }

    #loading {
        display: none;
        height: 3;
        margin: 0 1;
    }

    #loading.show {
        display: block;
    }

    .header-row {
        height: 3;
        padding: 0 1;
    }

    .header-row Input {
        width: 1fr;
    }
""")


SESSION_DIR = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share")) / "curlman" / "sessions"


def _session_path(name: str) -> Path:
    return SESSION_DIR / f"{name}.json"


def _load_session(name: str) -> dict:
    p = _session_path(name)
    if p.exists():
        try:
            return json.loads(p.read_text())
        except (json.JSONDecodeError, OSError):
            pass
    return {}


def _save_session(name: str, data: dict) -> None:
    SESSION_DIR.mkdir(parents=True, exist_ok=True)
    _session_path(name).write_text(json.dumps(data, indent=2))


class CurlmanApp(App):
    TITLE = "curlman"
    SUB_TITLE = "HTTP/3-capable curl wrapper"
    CSS = CSS
    BINDINGS = [
        Binding("ctrl+enter", "send", "Send Request", show=True),
        Binding("ctrl+q", "quit", "Quit", show=True),
        Binding("ctrl+x", "quit", "Quit", show=False),
    ]

    def __init__(self, session_name: str = "default", **kwargs):
        super().__init__(**kwargs)
        self.session_name = session_name
        self._session_data = _load_session(session_name)

    def on_mount(self) -> None:
        s = self._session_data
        if not s:
            return
        if "url" in s:
            self.query_one("#url-input", Input).value = s["url"]
        if "method" in s:
            self.query_one("#method-select", Select).value = s["method"]
        if "headers" in s:
            self.query_one("#headers-input", TextArea).text = s["headers"]
        if "body" in s:
            self.query_one("#body-input", TextArea).text = s["body"]
        if s.get("h3"):
            self.query_one("#h3-switch", Switch).value = True
        if s.get("h3_only"):
            self.query_one("#h3-only-switch", Switch).value = True
        if s.get("insecure"):
            self.query_one("#insecure-switch", Switch).value = True
        self.sub_title = f"session: {self.session_name}"

    def _persist_session(self) -> None:
        data = {
            "url": self.query_one("#url-input", Input).value,
            "method": self.query_one("#method-select", Select).value,
            "headers": self.query_one("#headers-input", TextArea).text,
            "body": self.query_one("#body-input", TextArea).text,
            "h3": self.query_one("#h3-switch", Switch).value,
            "h3_only": self.query_one("#h3-only-switch", Switch).value,
            "insecure": self.query_one("#insecure-switch", Switch).value,
        }
        _save_session(self.session_name, data)

    def compose(self) -> ComposeResult:
        yield Header()

        with Horizontal(id="url-bar"):
            yield Select(
                [(m, m) for m in ("GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS")],
                value="GET",
                id="method-select",
                allow_blank=False,
            )
            yield Input(placeholder="https://example.com/api/endpoint", id="url-input")
            yield Button("Send", variant="success", id="send-btn")

        with Horizontal(id="h3-row"):
            yield Label("HTTP/3")
            yield Switch(value=False, id="h3-switch")
            yield Label("H3-Only", id="h3-only-label")
            yield Switch(value=False, id="h3-only-switch")
            yield Label("Skip TLS Verify", id="insecure-label")
            yield Switch(value=False, id="insecure-switch")

        with Vertical(id="request-pane"):
            with TabbedContent("Headers", "Body"):
                with TabPane("Headers"):
                    yield TextArea(
                        "Content-Type: application/json",
                        language="properties",
                        id="headers-input",
                    )
                with TabPane("Body"):
                    with Vertical(id="body-tab"):
                        yield TextArea(id="body-input", language="json")
                        with Horizontal(id="body-toolbar"):
                            yield Button("Clear", variant="warning", id="clear-body-btn")

        yield LoadingIndicator(id="loading")

        with Vertical(id="response-area"):
            with TabbedContent("Body", "Headers", "Timing", "Info", "Raw"):
                with TabPane("Body"):
                    with VerticalScroll():
                        yield TextArea(read_only=True, id="resp-body")
                with TabPane("Headers"):
                    with VerticalScroll():
                        yield Static(id="resp-headers", classes="meta-panel")
                with TabPane("Timing"):
                    with VerticalScroll():
                        yield Static(id="resp-timing", classes="meta-panel")
                with TabPane("Info"):
                    with VerticalScroll():
                        yield Static(id="resp-info", classes="meta-panel")
                with TabPane("Raw"):
                    with VerticalScroll():
                        yield TextArea(read_only=True, id="resp-raw")

        with Horizontal(id="status-bar"):
            yield Label("Ready", id="status-label")

        yield Footer()

    def action_send(self) -> None:
        self._fire_request()

    @on(Button.Pressed, "#send-btn")
    def on_send_pressed(self) -> None:
        self._fire_request()

    @on(Button.Pressed, "#clear-body-btn")
    def on_clear_body_pressed(self) -> None:
        self.query_one("#body-input", TextArea).clear()

    @work(exclusive=True, thread=True)
    def _fire_request(self) -> None:
        url = self.query_one("#url-input", Input).value.strip()
        if not url:
            self._set_status("⚠  Enter a URL")
            return

        method = self.query_one("#method-select", Select).value
        h3 = self.query_one("#h3-switch", Switch).value
        h3_only = self.query_one("#h3-only-switch", Switch).value
        insecure = self.query_one("#insecure-switch", Switch).value
        raw_headers = self.query_one("#headers-input", TextArea).text.strip()
        body = self.query_one("#body-input", TextArea).text.strip()

        # Build curl command
        cmd = ["curl", "-s", "-i", "-L", "-v"]

        if h3_only:
            cmd.append("--http3-only")
        elif h3:
            cmd.append("--http3")

        if insecure:
            cmd.append("-k")

        if method == "GET":
            cmd += []  # GET is default, no need for -X
        else:
            cmd += ["-X", method]

        # Parse headers
        if raw_headers:
            for line in raw_headers.splitlines():
                line = line.strip()
                if line and ":" in line:
                    cmd += ["-H", line]

        # Body
        if body and method not in ("GET", "HEAD"):
            cmd += ["-d", body]

        # Write-out for metadata
        cmd += ["-w", "\n__CURLMAN_META__\n" + WRITE_OUT_FORMAT]
        cmd.append(url)

        self._persist_session()
        self._set_status(f"⏳ {method} {url} ...")
        loading = self.query_one("#loading")
        self.call_from_thread(loading.add_class, "show")

        t0 = time.monotonic()
        try:
            result = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=30,
            )
            elapsed = time.monotonic() - t0
        except FileNotFoundError:
            self._set_status("❌ curl not found in PATH")
            self.call_from_thread(loading.remove_class, "show")
            return
        except subprocess.TimeoutExpired:
            self._set_status("❌ Request timed out (30s)")
            self.call_from_thread(loading.remove_class, "show")
            return

        stderr = result.stderr.strip()
        stdout = result.stdout

        # If curl returned an error, show the error prominently
        if result.returncode != 0:
            error_msg = stderr or f"curl exited with code {result.returncode}"
            raw_text = f"$ {shlex.join(cmd)}\n\n--- EXIT CODE {result.returncode} ---\n"
            if stdout:
                raw_text += f"\n--- STDOUT ---\n{stdout}\n"
            if stderr:
                raw_text += f"\n--- STDERR ---\n{stderr}\n"
            error_display = f"[bold red]❌ curl error (exit code {result.returncode})[/bold red]\n\n{error_msg}"
            self.call_from_thread(self._update_response, f"Error: {error_msg}", error_display, "", "", raw_text)
            self._set_status(f"❌ {error_msg[:80]}")
            self.call_from_thread(loading.remove_class, "show")
            # Switch to Headers tab to show the error (it's a Static that supports markup)
            return

        # Parse output
        meta_info = {}
        resp_headers_str = ""
        resp_body_str = ""

        if "__CURLMAN_META__" in stdout:
            parts = stdout.rsplit("__CURLMAN_META__", 1)
            before_meta = parts[0]
            try:
                meta_info = json.loads(parts[1].strip())
            except json.JSONDecodeError:
                meta_info = {"_raw_meta": parts[1].strip()}

            # Split headers and body from the HTTP response
            # curl -i puts headers then blank line then body
            if "\r\n\r\n" in before_meta:
                resp_headers_str, resp_body_str = before_meta.split("\r\n\r\n", 1)
            elif "\n\n" in before_meta:
                resp_headers_str, resp_body_str = before_meta.split("\n\n", 1)
            else:
                resp_body_str = before_meta
        else:
            resp_body_str = stdout

        # Handle multiple header blocks (redirects)
        # Keep splitting on double newlines; the last headers block is the final response
        header_blocks = []
        remaining = resp_headers_str
        while True:
            if "\r\n\r\n" in remaining:
                block, remaining = remaining.split("\r\n\r\n", 1)
                header_blocks.append(block)
            elif "\n\n" in remaining:
                block, remaining = remaining.split("\n\n", 1)
                header_blocks.append(block)
            else:
                header_blocks.append(remaining)
                break

        # Try to pretty-print JSON body
        display_body = resp_body_str.strip()
        try:
            parsed = json.loads(display_body)
            display_body = json.dumps(parsed, indent=2)
            self.call_from_thread(self._set_body_language, "json")
        except (json.JSONDecodeError, ValueError):
            self.call_from_thread(self._set_body_language, None)

        http_code = meta_info.get("http_code", "?")
        http_ver = meta_info.get("http_version", "?")

        # http_code 000 means no HTTP response was received
        if str(http_code) == "000":
            error_msg = stderr or "No HTTP response received (status 000)"
            # Filter verbose lines for the useful error
            error_lines = [l for l in error_msg.splitlines() if not l.startswith(("* ", "{ ", "} "))]
            if not error_lines:
                error_lines = error_msg.splitlines()[-10:]  # last 10 lines of verbose
            display_body = f"\u274c No HTTP response received\n\ncurl verbose output:\n{error_msg}"

        # Status color
        status_emoji = "✅" if str(http_code).startswith("2") else (
            "🔁" if str(http_code).startswith("3") else (
                "⚠️" if str(http_code).startswith("4") else "❌"
            )
        )

        # Build timing display
        timing_text = self._build_timing(meta_info, elapsed)
        info_text = self._build_info(meta_info)
        headers_text = self._build_headers_display(header_blocks)

        # If there was stderr but request succeeded, show non-verbose warnings only
        if stderr and result.returncode == 0:
            # Filter out verbose lines (start with * > < { }) — those belong in Raw tab
            # Also filter curl informational notes (e.g. "Note: Unnecessary use of -X")
            warnings = [l for l in stderr.splitlines() if not l.startswith(("* ", "> ", "< ", "{ ", "} ", "Note:"))]
            if warnings:
                display_body = f"\u26a0 curl warnings:\n" + "\n".join(warnings) + "\n\n" + display_body

        # Raw verbose
        raw_text = f"$ {shlex.join(cmd)}\n\n"
        raw_text += f"--- STDOUT ---\n{stdout}\n\n"
        if stderr:
            raw_text += f"--- STDERR ---\n{stderr}\n"

        # Update UI
        self.call_from_thread(self._update_response, display_body, headers_text, timing_text, info_text, raw_text)
        self._set_status(f"{status_emoji} {http_code} | HTTP/{http_ver} | {elapsed:.3f}s | {len(resp_body_str)} bytes")
        self.call_from_thread(loading.remove_class, "show")

    def _set_body_language(self, lang: str | None) -> None:
        body_area = self.query_one("#resp-body", TextArea)
        body_area.language = lang

    def _build_timing(self, meta: dict, wall_time: float) -> str:
        lines = []
        lines.append("[b]⏱  Request Timing[/b]\n")
        timings = [
            ("DNS Lookup", "time_namelookup"),
            ("TCP Connect", "time_connect"),
            ("TLS Handshake", "time_appconnect"),
            ("Pre-Transfer", "time_pretransfer"),
            ("TTFB", "time_starttransfer"),
            ("Redirect", "time_redirect"),
            ("Total (curl)", "time_total"),
        ]
        for label, key in timings:
            val = meta.get(key, "?")
            try:
                secs = float(val)
                ms = secs * 1000
                bar = "█" * min(int(ms / 5), 40)
                lines.append(f"  {label:<18} {ms:>8.1f} ms  {bar}")
            except (ValueError, TypeError):
                lines.append(f"  {label:<18} {val}")
        lines.append(f"\n  {'Wall Clock':<18} {wall_time * 1000:>8.1f} ms")
        return "\n".join(lines)

    def _build_info(self, meta: dict) -> str:
        lines = []
        lines.append("[b]📡 Connection Info[/b]\n")
        info_fields = [
            ("Effective URL", "url_effective"),
            ("Scheme", "scheme"),
            ("HTTP Code", "http_code"),
            ("HTTP Version", "http_version"),
            ("Content Type", "content_type"),
            ("Remote", "remote_ip"),
            ("Remote Port", "remote_port"),
            ("Local", "local_ip"),
            ("Local Port", "local_port"),
            ("SSL Verify", "ssl_verify_result"),
            ("Redirects", "num_redirects"),
        ]
        for label, key in info_fields:
            val = meta.get(key, "—")
            lines.append(f"  {label:<18} {val}")

        lines.append("\n[b]📦 Transfer[/b]\n")
        size_fields = [
            ("Downloaded", "size_download"),
            ("Uploaded", "size_upload"),
            ("Headers Size", "size_header"),
            ("Request Size", "size_request"),
            ("DL Speed (B/s)", "speed_download"),
            ("UL Speed (B/s)", "speed_upload"),
        ]
        for label, key in size_fields:
            val = meta.get(key, "—")
            try:
                num = float(val)
                if num > 1024 * 1024:
                    val = f"{num / 1024 / 1024:.1f} MB"
                elif num > 1024:
                    val = f"{num / 1024:.1f} KB"
                else:
                    val = f"{num:.0f} B"
            except (ValueError, TypeError):
                pass
            lines.append(f"  {label:<18} {val}")
        return "\n".join(lines)

    def _build_headers_display(self, blocks: list[str]) -> str:
        lines = []
        for i, block in enumerate(blocks):
            if not block.strip():
                continue
            if len(blocks) > 1:
                lines.append(f"[b]Response {i + 1}[/b]\n")
            for hdr_line in block.strip().splitlines():
                if hdr_line.startswith("HTTP/"):
                    lines.append(f"[bold green]{hdr_line}[/bold green]")
                elif ":" in hdr_line:
                    key, val = hdr_line.split(":", 1)
                    lines.append(f"[bold cyan]{key}[/bold cyan]:{val}")
                else:
                    lines.append(hdr_line)
            lines.append("")
        return "\n".join(lines)

    def _update_response(self, body: str, headers: str, timing: str, info: str, raw: str) -> None:
        self.query_one("#resp-body", TextArea).text = body
        self.query_one("#resp-headers", Static).update(headers)
        self.query_one("#resp-timing", Static).update(timing)
        self.query_one("#resp-info", Static).update(info)
        self.query_one("#resp-raw", TextArea).text = raw

    def _set_status(self, msg: str) -> None:
        self.call_from_thread(self.query_one("#status-label", Label).update, msg)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="curlman — pretty curl TUI")
    parser.add_argument("--session", "-s", default="default", help="Session name (default: 'default')")
    args, _ = parser.parse_known_args()
    CurlmanApp(session_name=args.session).run()
