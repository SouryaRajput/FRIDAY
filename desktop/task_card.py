from typing import Optional, Dict, Any

try:
    from PyQt6.QtWidgets import (
        QFrame, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QProgressBar, QSizePolicy
    )
    from PyQt6.QtCore import Qt, pyqtSignal
    PYQT_AVAILABLE = True
except ImportError:
    PYQT_AVAILABLE = False


def format_task_update_payload(
    task_id: str,
    goal: str,
    status: str,
    completed_nodes: int,
    total_nodes: int,
    current_node: str = ""
) -> Dict[str, Any]:
    """Format payload dictionary sent via UDP IPC to the Desktop UI."""
    progress = round(completed_nodes / total_nodes, 2) if total_nodes > 0 else 0.0
    return {
        "type": "task_update",
        "task_id": task_id,
        "goal": goal,
        "status": status,
        "completed_nodes": completed_nodes,
        "total_nodes": total_nodes,
        "current_node": current_node,
        "progress": progress
    }


def format_approval_request_payload(
    action_id: str,
    command: str,
    tier: int = 2,
    reason: str = ""
) -> Dict[str, Any]:
    """Format payload dictionary for Tier 2 operations requiring user confirmation."""
    return {
        "type": "approval_request",
        "action_id": action_id,
        "command": command,
        "tier": tier,
        "reason": reason
    }


class TaskCardState:
    """Non-GUI state container for active background task progress and approval flow."""

    def __init__(self, task_id: str, goal: str):
        self.task_id = task_id
        self.goal = goal
        self.status = "pending"
        self.completed_nodes = 0
        self.total_nodes = 0
        self.current_node = ""
        self.has_pending_approval = False
        self.pending_action_id: Optional[str] = None
        self.pending_command: Optional[str] = None
        self.pending_reason: Optional[str] = None

    @property
    def progress_percent(self) -> int:
        if self.total_nodes <= 0:
            return 0
        return int((self.completed_nodes / self.total_nodes) * 100)

    def update(
        self,
        status: str,
        completed: int = 0,
        total: int = 0,
        current: str = ""
    ):
        self.status = status
        self.completed_nodes = completed
        self.total_nodes = total
        self.current_node = current

    def request_approval(self, action_id: str, command: str, reason: str = ""):
        self.has_pending_approval = True
        self.pending_action_id = action_id
        self.pending_command = command
        self.pending_reason = reason

    def resolve_approval(self, approved: bool):
        self.has_pending_approval = False
        self.pending_action_id = None
        self.pending_command = None
        self.pending_reason = None


if PYQT_AVAILABLE:
    class TaskCardWidget(QFrame):
        """
        Desktop UI Task Progress Card.
        Soft glass aesthetic with real-time progress bar, step label,
        and interactive Approve/Deny buttons for Tier 2 operations.
        """

        approval_resolved = pyqtSignal(str, bool)  # action_id, approved

        def __init__(self, parent=None):
            super().__init__(parent)
            self.state: Optional[TaskCardState] = None
            self._build_ui()
            self.hide()

        def _build_ui(self):
            self.setStyleSheet("""
                QFrame {
                    background: rgba(255, 255, 255, 0.45);
                    border: 1px solid rgba(179, 136, 255, 0.25);
                    border-radius: 16px;
                    padding: 12px;
                }
            """)
            layout = QVBoxLayout(self)
            layout.setSpacing(8)

            # Title & status row
            header_layout = QHBoxLayout()
            self.goal_label = QLabel("Active Task")
            self.goal_label.setStyleSheet("font-size: 13px; font-weight: 700; color: #4B286D;")
            header_layout.addWidget(self.goal_label)

            header_layout.addStretch()

            self.status_badge = QLabel("RUNNING")
            self.status_badge.setStyleSheet("""
                background: rgba(16, 185, 129, 0.15);
                color: #0D9488;
                font-size: 10px;
                font-weight: 700;
                border-radius: 8px;
                padding: 3px 8px;
            """)
            header_layout.addWidget(self.status_badge)
            layout.addLayout(header_layout)

            # Progress Bar
            self.progress_bar = QProgressBar()
            self.progress_bar.setRange(0, 100)
            self.progress_bar.setValue(0)
            self.progress_bar.setFixedHeight(6)
            self.progress_bar.setTextVisible(False)
            self.progress_bar.setStyleSheet("""
                QProgressBar {
                    background: rgba(179, 136, 255, 0.15);
                    border-radius: 3px;
                }
                QProgressBar::chunk {
                    background: qlineargradient(x1:0, y1:0, x2:1, y2:0, stop:0 #A855F7, stop:1 #EC4899);
                    border-radius: 3px;
                }
            """)
            layout.addWidget(self.progress_bar)

            # Current step label
            self.step_label = QLabel("Initializing steps...")
            self.step_label.setStyleSheet("font-size: 11px; color: rgba(80, 55, 120, 0.7);")
            layout.addWidget(self.step_label)

            # Approval Box
            self.approval_box = QFrame()
            self.approval_box.setStyleSheet("""
                background: rgba(254, 243, 199, 0.6);
                border: 1px solid rgba(245, 158, 11, 0.35);
                border-radius: 10px;
                padding: 8px;
            """)
            app_layout = QVBoxLayout(self.approval_box)
            app_layout.setSpacing(6)

            self.approval_msg = QLabel("⚠️ Consequential Operation Requires Approval")
            self.approval_msg.setStyleSheet("font-size: 11px; font-weight: 600; color: #92400E;")
            app_layout.addWidget(self.approval_msg)

            self.command_preview = QLabel("command")
            self.command_preview.setTextFormat(Qt.TextFormat.PlainText)
            self.command_preview.setWordWrap(True)
            self.command_preview.setStyleSheet("font-family: monospace; font-size: 10px; color: #78350F;")
            app_layout.addWidget(self.command_preview)

            btn_layout = QHBoxLayout()
            btn_layout.addStretch()

            self.deny_btn = QPushButton("Deny")
            self.deny_btn.setStyleSheet("""
                background: rgba(239, 68, 68, 0.15);
                color: #DC2626;
                border-radius: 6px;
                padding: 4px 12px;
                font-weight: 600;
            """)
            self.deny_btn.clicked.connect(lambda: self._on_resolve(False))
            btn_layout.addWidget(self.deny_btn)

            self.approve_btn = QPushButton("Approve")
            self.approve_btn.setStyleSheet("""
                background: rgba(16, 185, 129, 0.2);
                color: #059669;
                border-radius: 6px;
                padding: 4px 12px;
                font-weight: 600;
            """)
            self.approve_btn.clicked.connect(lambda: self._on_resolve(True))
            btn_layout.addWidget(self.approve_btn)

            app_layout.addLayout(btn_layout)
            layout.addWidget(self.approval_box)
            self.approval_box.hide()

        def apply_update(self, payload: Dict[str, Any]):
            if not self.state or self.state.task_id != payload.get("task_id"):
                self.state = TaskCardState(payload.get("task_id", ""), payload.get("goal", "Active Task"))
            
            self.state.update(
                status=payload.get("status", "running"),
                completed=payload.get("completed_nodes", 0),
                total=payload.get("total_nodes", 0),
                current=payload.get("current_node", "")
            )
            self.goal_label.setText(self.state.goal)
            self.status_badge.setText(self.state.status.upper())
            self.progress_bar.setValue(self.state.progress_percent)
            self.step_label.setText(f"Step {self.state.completed_nodes}/{self.state.total_nodes}: {self.state.current_node}")
            self.show()

        def apply_approval_request(self, payload: Dict[str, Any]):
            if payload.get("closed"):
                if self.state and self.state.pending_action_id == payload.get("action_id"):
                    self.state.resolve_approval(False)
                    self.approval_box.hide()
                return
            if not self.state:
                self.state = TaskCardState("pending_task", "Pending Task")
            self.state.request_approval(
                action_id=payload.get("action_id", ""),
                command=payload.get("command", ""),
                reason=payload.get("reason", "")
            )
            self.command_preview.setText(self.state.pending_command)
            self.approval_box.show()
            self.show()

        def _on_resolve(self, approved: bool):
            if self.state and self.state.pending_action_id:
                aid = self.state.pending_action_id
                self.state.resolve_approval(approved)
                self.approval_box.hide()
                self.approval_resolved.emit(aid, approved)

