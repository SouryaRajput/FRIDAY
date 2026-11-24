import sys
import shutil
import html
from typing import List, Tuple, Optional, Callable

from prompt_toolkit.application import Application
from prompt_toolkit.patch_stdout import patch_stdout
from prompt_toolkit.layout import Layout, HSplit, Window, ConditionalContainer
from prompt_toolkit.layout.controls import FormattedTextControl, BufferControl
from prompt_toolkit.buffer import Buffer
from prompt_toolkit.filters import Condition
from prompt_toolkit.formatted_text import HTML
from prompt_toolkit.key_binding import KeyBindings
from prompt_toolkit.key_binding.defaults import load_key_bindings
from prompt_toolkit.key_binding import merge_key_bindings
from prompt_toolkit.layout.containers import VSplit


class TerminalChatUI:
    def __init__(self):
        self.state: str = "Sleeping"
        self.show_matrix: bool = False
        self.last_matrix: Optional[List[Tuple[str, str, str]]] = None
        self.last_total_ms: Optional[float] = None
        self.app: Optional[Application] = None
        self.on_submit: Optional[Callable[[str], None]] = None
        self.input_buffer: Buffer = Buffer()

    def _get_top_border(self) -> HTML:
        cols = shutil.get_terminal_size((80, 24)).columns
        border_len = max(20, cols - 2)
        return HTML(f"<style fg='#555555'>{'─' * border_len}</style>")

    def _get_bottom_border(self) -> HTML:
        cols = shutil.get_terminal_size((80, 24)).columns
        border_len = max(20, cols - 2)
        return HTML(f"<style fg='#555555'>{'─' * border_len}</style>")

    def _get_status(self) -> HTML:
        # State colors:
        # Processing: yellow, Listening: blue, Speaking: green, Sleeping: white
        color_map = {
            "Processing": "ansiyellow",
            "Listening": "ansiblue",
            "Speaking": "ansigreen",
            "Sleeping": "ansiwhite"
        }
        color = color_map.get(self.state, "ansiwhite")
        return HTML(f"<{color}>{html.escape(self.state)}</{color}> ")

    def _get_matrix_popup(self) -> HTML:
        cols = shutil.get_terminal_size((80, 24)).columns
        box_width = min(68, max(40, cols - 4))
        inner = box_width - 4
        border_dashes = "─" * max(2, inner - 20)
        lines = [f"<ansicyan>┌─ ⏱️  LATENCY METRICS {border_dashes}┐</ansicyan>"]
        if self.last_matrix:
            for item in self.last_matrix:
                if isinstance(item, (tuple, list)) and len(item) == 3:
                    t_str, name, d_str = item
                    content = f"{t_str} {name:<22} ({d_str})"
                else:
                    content = str(item)
                padded = f"{content:<{inner}}"
                lines.append(f"<ansicyan>│</ansicyan> {html.escape(padded)} <ansicyan>│</ansicyan>")
        else:
            padded = f"{'No latency metrics recorded yet.':<{inner}}"
            lines.append(f"<ansicyan>│</ansicyan> {html.escape(padded)} <ansicyan>│</ansicyan>")
        lines.append(f"<ansicyan>├{'─' * (inner + 2)}┤</ansicyan>")
        esc_str = html.escape(f"{'[ESC] Close popup':<{inner}}")
        lines.append(f"<ansicyan>│</ansicyan> <style fg='#888888'>{esc_str}</style> <ansicyan>│</ansicyan>")
        lines.append(f"<ansicyan>└{'─' * (inner + 2)}┘</ansicyan>")
        return HTML("\n".join(lines))

    def set_state(self, new_state: str):
        self.state = new_state.capitalize()
        if self.app and self.app.is_running:
            self.app.invalidate()

    def set_matrix(self, matrix_data: list, total_ms: Optional[float] = None):
        self.last_matrix = matrix_data
        if total_ms is not None:
            self.last_total_ms = total_ms
        if self.app and self.app.is_running and self.show_matrix:
            self.app.invalidate()

    def toggle_matrix(self, show: Optional[bool] = None):
        if show is None:
            self.show_matrix = not self.show_matrix
        else:
            self.show_matrix = show
        if self.app and self.app.is_running:
            self.app.invalidate()

    def print_transcript(self, text: str):
        """Clean transcript printing that renders safely above the chatbar."""
        if not text:
            return
        clean = text.rstrip()
        # When UI is running, patch_stdout directs this cleanly above the chatbar
        print(clean)
        print()

    def is_transcript_junk(self, text: str) -> bool:
        """Detect whether input is an accidental paste of terminal output or log transcript."""
        transcript_markers = [
            "EVENT:", "[GRAPH]", "[BG]", "Orion:", "You:", "[UI]",
            "[Voice Engine]", "[PIPELINE]", "[AGENT]", "STATE CHANGE:",
            "LATENCY METRICS", "ALSA lib", "snd_pcm"
        ]
        return (text.count("\n") >= 2 or len(text) > 300) and any(marker in text for marker in transcript_markers)

    def process_input(self, text: str) -> Optional[str]:
        """
        Process terminal input text. Returns submitted text if valid,
        or None if command handled internally or ignored.
        """
        clean = text.strip()
        if not clean:
            return None

        if self.is_transcript_junk(clean):
            self.print_transcript("[UI] Ignored pasted terminal transcript.")
            return None

        if clean == "/matrix" or clean.endswith("/matrix"):
            self.toggle_matrix()
            return None

        if clean in ("/quit", "/exit"):
            if self.app and self.app.is_running:
                self.app.exit()
            return None

        return clean

    def run(self, on_submit: Optional[Callable[[str], None]] = None):
        """Run the interactive chatbar interface on the main thread."""
        self.on_submit = on_submit
        if not sys.stdin.isatty():
            # Non-interactive / pipe fallback
            for line in sys.stdin:
                to_submit = self.process_input(line)
                if to_submit and self.on_submit:
                    self.on_submit(to_submit)
            return

        kb = KeyBindings()

        @kb.add('escape')
        def handle_esc(event):
            if self.show_matrix:
                self.show_matrix = False
                event.app.invalidate()

        @kb.add('c-c')
        def handle_ctrl_c(event):
            event.app.exit()

        @kb.add('enter')
        def handle_enter(event):
            text = self.input_buffer.text
            self.input_buffer.reset()
            to_submit = self.process_input(text)
            if to_submit and self.on_submit:
                self.on_submit(to_submit)

        all_kb = merge_key_bindings([load_key_bindings(), kb])

        prompt_control = VSplit([
            Window(content=FormattedTextControl(lambda: HTML("<style fg='#d8b4fe'><b>&gt; </b></style>")), width=2, dont_extend_width=True),
            Window(content=BufferControl(buffer=self.input_buffer), height=1, wrap_lines=False)
        ], height=1)

        status_row = VSplit([
            Window(height=1),
            Window(content=FormattedTextControl(self._get_status), dont_extend_width=True, height=1)
        ], height=1)

        layout = Layout(
            HSplit([
                Window(char='─', height=1, style='fg:#555555'),
                prompt_control,
                Window(char='─', height=1, style='fg:#555555'),
                ConditionalContainer(
                    content=Window(
                        content=FormattedTextControl(self._get_matrix_popup),
                        height=lambda: (len(self.last_matrix) + 4) if self.last_matrix else 5,
                        wrap_lines=False
                    ),
                    filter=Condition(lambda: self.show_matrix)
                ),
                status_row,
            ])
        )

        self.app = Application(
            layout=layout,
            key_bindings=all_kb,
            full_screen=False
        )

        with patch_stdout():
            self.app.run()


# Global singleton instance
terminal_ui = TerminalChatUI()
