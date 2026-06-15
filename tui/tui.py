"""
Feature Flag & Config Manager — Textual TUI
Controls: Tab=cycle focus, Space=toggle flag, N=new, D=delete, E=edit, Q=quit
"""

import asyncio
import json
import httpx
import websockets
from textual import on, work
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Container, Horizontal, Vertical, ScrollableContainer
from textual.reactive import reactive
from textual.widgets import (
    Header, Footer, DataTable, Label, Static, Input,
    Button, RichLog, Select
)
from textual.screen import ModalScreen
from textual.css.query import NoMatches
from rich.text import Text
from rich.panel import Panel
import time

BASE_URL = "http://127.0.0.1:8000"
WS_URL   = "ws://127.0.0.1:8000/ws"

# ─── Modal: Create / Edit Flag ────────────────────────────────────────────────

class FlagModal(ModalScreen):
    CSS = """
    FlagModal {
        align: center middle;
    }
    #modal-container {
        width: 60;
        height: auto;
        background: $surface;
        border: thick $primary;
        padding: 1 2;
    }
    #modal-container Label { margin-bottom: 1; color: $text-muted; }
    #modal-container Input { margin-bottom: 1; }
    #modal-buttons { margin-top: 1; }
    """

    def __init__(self, flag: dict | None = None):
        super().__init__()
        self.flag = flag  # None = create mode

    def compose(self) -> ComposeResult:
        f = self.flag or {}
        with Container(id="modal-container"):
            yield Label("━━━  " + ("Edit Flag" if self.flag else "New Flag") + "  ━━━")
            yield Label("Name")
            yield Input(value=f.get("name", ""), placeholder="e.g. dark_mode_v2", id="flag-name",
                        disabled=bool(self.flag))
            yield Label("Description")
            yield Input(value=f.get("description", ""), placeholder="Short description", id="flag-desc")
            yield Label("Targeting  (everyone / beta / internal)")
            yield Input(value=f.get("targeting", "everyone"), id="flag-targeting")
            yield Label("Rollout %  (1–100)")
            yield Input(value=str(f.get("rollout_pct", 100)), id="flag-rollout")
            with Horizontal(id="modal-buttons"):
                yield Button("Save", variant="primary", id="save-btn")
                yield Button("Cancel", id="cancel-btn")

    @on(Button.Pressed, "#save-btn")
    async def save(self):
        name      = self.query_one("#flag-name", Input).value.strip()
        desc      = self.query_one("#flag-desc", Input).value.strip()
        targeting = self.query_one("#flag-targeting", Input).value.strip() or "everyone"
        rollout   = int(self.query_one("#flag-rollout", Input).value.strip() or "100")

        if not name:
            return

        async with httpx.AsyncClient() as client:
            if self.flag:
                await client.patch(f"{BASE_URL}/flags/{name}",
                                   json={"description": desc, "targeting": targeting, "rollout_pct": rollout})
            else:
                await client.post(f"{BASE_URL}/flags",
                                  json={"name": name, "description": desc,
                                        "targeting": targeting, "rollout_pct": rollout})
        self.dismiss(True)

    @on(Button.Pressed, "#cancel-btn")
    def cancel(self):
        self.dismiss(False)


# ─── Modal: Create / Edit Config ─────────────────────────────────────────────

class ConfigModal(ModalScreen):
    CSS = """
    ConfigModal { align: center middle; }
    #cfg-container {
        width: 60; height: auto;
        background: $surface; border: thick $primary; padding: 1 2;
    }
    #cfg-container Label { margin-bottom: 1; color: $text-muted; }
    #cfg-container Input { margin-bottom: 1; }
    #cfg-buttons { margin-top: 1; }
    """

    def __init__(self, config: dict | None = None):
        super().__init__()
        self.config = config

    def compose(self) -> ComposeResult:
        c = self.config or {}
        with Container(id="cfg-container"):
            yield Label("━━━  " + ("Edit Config" if self.config else "New Config") + "  ━━━")
            yield Label("Key")
            yield Input(value=c.get("key", ""), placeholder="e.g. welcome_message", id="cfg-key",
                        disabled=bool(self.config))
            yield Label("Value")
            yield Input(value=c.get("value", ""), placeholder="e.g. Hello World", id="cfg-value")
            yield Label("Type  (string / int / float / bool)")
            yield Input(value=c.get("value_type", "string"), id="cfg-type")
            with Horizontal(id="cfg-buttons"):
                yield Button("Save", variant="primary", id="cfg-save")
                yield Button("Cancel", id="cfg-cancel")

    @on(Button.Pressed, "#cfg-save")
    async def save(self):
        key   = self.query_one("#cfg-key", Input).value.strip()
        value = self.query_one("#cfg-value", Input).value.strip()
        vtype = self.query_one("#cfg-type", Input).value.strip() or "string"
        if not key or not value:
            return
        async with httpx.AsyncClient() as client:
            if self.config:
                await client.patch(f"{BASE_URL}/configs/{key}", json={"value": value, "value_type": vtype})
            else:
                await client.post(f"{BASE_URL}/configs", json={"key": key, "value": value, "value_type": vtype})
        self.dismiss(True)

    @on(Button.Pressed, "#cfg-cancel")
    def cancel(self):
        self.dismiss(False)


# ─── Main TUI App ─────────────────────────────────────────────────────────────

class FlagManagerApp(App):
    TITLE = "🚀 Feature Flag & Config Manager"
    CSS = """
    Screen {
        layout: vertical;
    }

    #top-bar {
        height: 3;
        background: $boost;
        padding: 0 2;
        content-align: center middle;
        color: $text;
    }

    #main-layout {
        layout: horizontal;
        height: 1fr;
    }

    /* Left panel: flags */
    #left-panel {
        width: 55%;
        border: round $primary;
        padding: 0 1;
        margin: 0 1 0 0;
    }

    /* Right panel: configs + log */
    #right-panel {
        width: 45%;
        layout: vertical;
    }

    #config-pane {
        height: 55%;
        border: round $accent;
        padding: 0 1;
        margin-bottom: 1;
    }

    #log-pane {
        height: 1fr;
        border: round $surface-lighten-2;
        padding: 0 1;
    }

    .pane-title {
        background: $primary;
        color: $background;
        text-align: center;
        text-style: bold;
        padding: 0 1;
        margin-bottom: 1;
    }

    .config-title {
        background: $accent;
        color: $background;
        text-align: center;
        text-style: bold;
        padding: 0 1;
        margin-bottom: 1;
    }

    .log-title {
        background: $surface-lighten-2;
        color: $text-muted;
        text-align: center;
        padding: 0 1;
        margin-bottom: 1;
    }

    DataTable { height: 1fr; }

    #status-bar {
        height: 1;
        background: $surface;
        padding: 0 2;
        color: $text-muted;
    }
    """

    BINDINGS = [
        Binding("q",     "quit",          "Quit"),
        Binding("space", "toggle_flag",   "Toggle Flag"),
        Binding("n",     "new_item",      "New"),
        Binding("e",     "edit_item",     "Edit"),
        Binding("d",     "delete_item",   "Delete"),
        Binding("tab",   "focus_next",    "Switch Panel"),
        Binding("r",     "refresh",       "Refresh"),
    ]

    flags:   reactive = reactive([])
    configs: reactive = reactive([])
    clients: reactive = reactive(0)
    focus_panel: reactive = reactive("flags")  # "flags" or "configs"

    def compose(self) -> ComposeResult:
        yield Header()
        with Container(id="top-bar"):
            yield Static("Self-Hosted Feature Flag & Remote Config Engine", id="top-label")

        with Horizontal(id="main-layout"):
            # Left — flags
            with Vertical(id="left-panel"):
                yield Static("  FEATURE FLAGS", classes="pane-title")
                yield DataTable(id="flags-table", cursor_type="row", zebra_stripes=True)

            # Right — configs + event log
            with Vertical(id="right-panel"):
                with Vertical(id="config-pane"):
                    yield Static("  CONFIG VARIABLES", classes="config-title")
                    yield DataTable(id="configs-table", cursor_type="row", zebra_stripes=True)

                with Vertical(id="log-pane"):
                    yield Static("  EVENT LOG", classes="log-title")
                    yield RichLog(id="event-log", markup=True, wrap=True)

        yield Static("", id="status-bar")
        yield Footer()

    def on_mount(self):
        # Setup flag table columns
        ft = self.query_one("#flags-table", DataTable)
        ft.add_columns("Name", "State", "Targeting", "Rollout", "Description")

        # Setup config table columns
        ct = self.query_one("#configs-table", DataTable)
        ct.add_columns("Key", "Value", "Type")

        # Start WebSocket listener + initial load
        self.load_data()
        self.ws_listener()

    # ── Data Loading ───────────────────────────────────────────────────────────

    @work(thread=False)
    async def load_data(self):
        try:
            async with httpx.AsyncClient() as client:
                flags_r   = await client.get(f"{BASE_URL}/flags",   timeout=5)
                configs_r = await client.get(f"{BASE_URL}/configs", timeout=5)
                health_r  = await client.get(f"{BASE_URL}/health",  timeout=5)
                self.flags   = flags_r.json()
                self.configs = configs_r.json()
                self.clients = health_r.json().get("connected_clients", 0)
                self._refresh_tables()
        except Exception as e:
            self._log(f"[red]⚠ Could not connect to server: {e}[/red]")

    def _refresh_tables(self):
        ft = self.query_one("#flags-table", DataTable)
        ft.clear()
        for f in self.flags:
            state = Text("● ON ", style="bold green") if f["enabled"] else Text("○ OFF", style="dim red")
            target_badge = {"everyone": "🌍 Everyone", "beta": "🧪 Beta", "internal": "🔒 Internal"}.get(
                f["targeting"], f["targeting"])
            rollout = f"{'🟩' * (f['rollout_pct'] // 10)}{'⬜' * (10 - f['rollout_pct'] // 10)} {f['rollout_pct']}%"
            ft.add_row(f["name"], state, target_badge, rollout, f["description"], key=f["name"])

        ct = self.query_one("#configs-table", DataTable)
        ct.clear()
        for c in self.configs:
            ct.add_row(c["key"], c["value"], f"[dim]{c['value_type']}[/dim]", key=c["key"])

        self._update_status()

    def _update_status(self):
        try:
            bar = self.query_one("#status-bar", Static)
            bar.update(
                f" 🚩 {len(self.flags)} flags  "
                f"({'[green]' + str(sum(1 for f in self.flags if f['enabled'])) + '[/green]'} ON)  │  "
                f"⚙ {len(self.configs)} configs  │  "
                f"📡 {self.clients} client(s) connected  │  "
                f"Focus: [bold]{'FLAGS' if self.focus_panel == 'flags' else 'CONFIGS'}[/bold]"
            )
        except NoMatches:
            pass

    def _log(self, msg: str):
        ts = time.strftime("%H:%M:%S")
        try:
            log = self.query_one("#event-log", RichLog)
            log.write(f"[dim]{ts}[/dim]  {msg}")
        except NoMatches:
            pass

    # ── WebSocket Listener ─────────────────────────────────────────────────────

    @work(thread=False, exclusive=True)
    async def ws_listener(self):
        while True:
            try:
                async with websockets.connect(WS_URL) as ws:
                    self._log("[green]● WebSocket connected[/green]")
                    async for raw in ws:
                        msg = json.loads(raw)
                        self._handle_ws_event(msg["event"], msg["data"])
            except Exception as e:
                self._log(f"[yellow]WS disconnected, retrying… ({e})[/yellow]")
                await asyncio.sleep(3)

    def _handle_ws_event(self, event: str, data: dict):
        if event == "snapshot":
            self.flags   = data["flags"]
            self.configs = data["configs"]
            self._refresh_tables()
            self._log("[dim]Received server snapshot[/dim]")
            return

        if "flag" in event:
            name = data.get("name", "?")
            if event == "flag_created":
                self.flags.append(data)
                self._log(f"[cyan]✚ Flag created:[/cyan] {name}")
            elif event == "flag_updated":
                self.flags = [data if f["name"] == name else f for f in self.flags]
                state = "ON" if data.get("enabled") else "OFF"
                self._log(f"[yellow]✎ Flag updated:[/yellow] {name} → {state}")
            elif event == "flag_deleted":
                self.flags = [f for f in self.flags if f["name"] != name]
                self._log(f"[red]✖ Flag deleted:[/red] {name}")

        elif "config" in event:
            key = data.get("key", "?")
            if event == "config_created":
                self.configs.append(data)
                self._log(f"[cyan]✚ Config created:[/cyan] {key}")
            elif event == "config_updated":
                self.configs = [data if c["key"] == key else c for c in self.configs]
                self._log(f"[yellow]✎ Config updated:[/yellow] {key} = {data.get('value')}")
            elif event == "config_deleted":
                self.configs = [c for c in self.configs if c["key"] != key]
                self._log(f"[red]✖ Config deleted:[/red] {key}")

        self._refresh_tables()

    # ── Actions ───────────────────────────────────────────────────────────────

    def action_toggle_flag(self):
        if self.focus_panel != "flags":
            return
        ft = self.query_one("#flags-table", DataTable)
        if ft.cursor_row < 0 or ft.cursor_row >= len(self.flags):
            return
        flag = self.flags[ft.cursor_row]
        self.toggle_flag_async(flag["name"], not flag["enabled"])

    @work(thread=False)
    async def toggle_flag_async(self, name: str, new_state: bool):
        async with httpx.AsyncClient() as client:
            await client.patch(f"{BASE_URL}/flags/{name}", json={"enabled": new_state})

    def action_new_item(self):
        if self.focus_panel == "flags":
            self.push_screen(FlagModal(), self._on_modal_done)
        else:
            self.push_screen(ConfigModal(), self._on_modal_done)

    def action_edit_item(self):
        if self.focus_panel == "flags":
            ft = self.query_one("#flags-table", DataTable)
            if ft.cursor_row < 0 or ft.cursor_row >= len(self.flags):
                return
            self.push_screen(FlagModal(self.flags[ft.cursor_row]), self._on_modal_done)
        else:
            ct = self.query_one("#configs-table", DataTable)
            if ct.cursor_row < 0 or ct.cursor_row >= len(self.configs):
                return
            self.push_screen(ConfigModal(self.configs[ct.cursor_row]), self._on_modal_done)

    def _on_modal_done(self, result):
        pass  # WS event will refresh automatically

    def action_delete_item(self):
        if self.focus_panel == "flags":
            ft = self.query_one("#flags-table", DataTable)
            if ft.cursor_row < 0 or ft.cursor_row >= len(self.flags):
                return
            self.delete_flag_async(self.flags[ft.cursor_row]["name"])
        else:
            ct = self.query_one("#configs-table", DataTable)
            if ct.cursor_row < 0 or ct.cursor_row >= len(self.configs):
                return
            self.delete_config_async(self.configs[ct.cursor_row]["key"])

    @work(thread=False)
    async def delete_flag_async(self, name: str):
        async with httpx.AsyncClient() as client:
            await client.delete(f"{BASE_URL}/flags/{name}")

    @work(thread=False)
    async def delete_config_async(self, key: str):
        async with httpx.AsyncClient() as client:
            await client.delete(f"{BASE_URL}/configs/{key}")

    def action_refresh(self):
        self.load_data()

    def action_focus_next(self):
        if self.focus_panel == "flags":
            self.focus_panel = "configs"
            self.query_one("#configs-table", DataTable).focus()
        else:
            self.focus_panel = "flags"
            self.query_one("#flags-table", DataTable).focus()
        self._update_status()

    @on(DataTable.RowHighlighted)
    def on_row_highlighted(self, event: DataTable.RowHighlighted):
        if event.data_table.id == "flags-table":
            self.focus_panel = "flags"
        else:
            self.focus_panel = "configs"
        self._update_status()


if __name__ == "__main__":
    FlagManagerApp().run()
