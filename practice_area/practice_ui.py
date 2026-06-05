import os
from PyQt6.QtWidgets import QWidget, QVBoxLayout, QHBoxLayout, QLabel
from PyQt6.QtCore import Qt, QUrl
from PyQt6.QtGui import QFont
from PyQt6.QtWebEngineWidgets import QWebEngineView
from PyQt6.QtWebEngineCore import QWebEnginePage
from practice_area.database import get_question, submit_answer, get_user_elo

HTML_TEMPLATE = """
<!DOCTYPE html>
<html>
<head>
    <script>
        MathJax = {{
          tex: {{
            inlineMath: [['$', '$'], ['\\\\(', '\\\\)']]
          }}
        }};
    </script>
    <script id="MathJax-script" async src="https://cdn.jsdelivr.net/npm/mathjax@3/es5/tex-mml-chtml.js"></script>
    <style>
        body {{
            background-color: #12100E;
            color: #E8E6E3;
            font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
            font-size: 20px;
            line-height: 1.6;
            padding: 30px;
            margin: 0;
        }}
        .question {{
            margin-bottom: 30px;
        }}
        .option-btn {{
            display: block;
            width: 100%;
            background-color: #1C1916;
            color: #E8E6E3;
            border: 1px solid #332D28;
            border-radius: 12px;
            padding: 15px;
            margin-bottom: 15px;
            text-align: left;
            font-size: 18px;
            cursor: pointer;
            transition: all 0.15s ease;
            box-shadow: 0 4px 15px rgba(0,0,0,0.2);
        }}
        .option-btn:hover {{
            background-color: #25211D;
            border: 1px solid #4A423B;
            transform: translateY(-2px);
            box-shadow: 0 6px 20px rgba(0,0,0,0.3);
        }}
        .option-btn:active {{
            transform: scale(0.98);
        }}
        .selected {{
            border: 2px solid #C5A059 !important;
            background-color: #2D271D !important;
        }}
        .correct {{
            background-color: #2e7d32 !important;
            border: 2px solid #4caf50 !important;
        }}
        .incorrect {{
            background-color: #c62828 !important;
            border: 2px solid #ef5350 !important;
        }}
        .disabled {{
            pointer-events: none;
            opacity: 0.8;
        }}
        .solution {{
            margin-top: 40px;
            padding: 25px;
            background-color: #1A1714;
            border-left: 4px solid #C5A059;
            border-radius: 8px;
            display: none;
            animation: slideDown 0.5s ease forwards;
            box-shadow: 0 4px 15px rgba(0,0,0,0.15);
            white-space: pre-wrap;
            line-height: 1.8;
            font-size: 18px;
            color: #D3D0CB;
        }}
        @keyframes slideDown {{
            from {{ opacity: 0; transform: translateY(-10px); }}
            to {{ opacity: 1; transform: translateY(0); }}
        }}
        .action-btn {{
            margin-top: 30px;
            background-color: transparent;
            color: #C5A059;
            border: 2px solid #C5A059;
            border-radius: 6px;
            padding: 10px 24px;
            font-size: 16px;
            font-weight: 600;
            cursor: pointer;
            transition: all 0.25s ease;
        }}
        .action-btn:hover {{
            background-color: #C5A059;
            color: #12100E;
            box-shadow: 0 0 15px rgba(197, 160, 89, 0.4);
        }}
        .int-input {{
            background-color: #1C1916;
            color: #E8E6E3;
            border: 2px solid #332D28;
            border-radius: 8px;
            padding: 15px;
            font-size: 20px;
            width: 50%;
            display: block;
            margin-bottom: 20px;
            outline: none;
            transition: border 0.2s;
        }}
        .int-input:focus {{
            border: 2px solid #C5A059;
            box-shadow: 0 0 10px rgba(197, 160, 89, 0.2);
        }}
        .source-tag {{
            display: inline-block;
            background-color: #2D271D;
            color: #C5A059;
            font-size: 14px;
            font-weight: bold;
            padding: 4px 10px;
            border-radius: 4px;
            margin-top: 10px;
            margin-bottom: 20px;
        }}
    </style>
    <script>
        const correctOpt = "{correct_opt}";
        const qType = "{q_type}";
        let selectedOptions = new Set();
        
        function handleOptionClick(selectedLetter) {{
            if (qType === "MCQ") {{
                submitAnswer(selectedLetter);
            }} else if (qType === "MCQ-M") {{
                const btn = document.getElementById('btn-' + selectedLetter);
                if (selectedOptions.has(selectedLetter)) {{
                    selectedOptions.delete(selectedLetter);
                    btn.classList.remove('selected');
                }} else {{
                    selectedOptions.add(selectedLetter);
                    btn.classList.add('selected');
                }}
            }}
        }}

        function submitAnswer(givenAnswer = null) {{
            let isCorrect = false;
            
            document.querySelectorAll('.option-btn, .int-input, #submitBtn').forEach(el => el.classList.add('disabled'));

            if (qType === "MCQ") {{
                const selectedLetter = givenAnswer;
                isCorrect = (selectedLetter === correctOpt);
                const selectedBtn = document.getElementById('btn-' + selectedLetter);
                
                if (isCorrect) {{
                    selectedBtn.classList.add('correct');
                }} else {{
                    selectedBtn.classList.add('incorrect');
                    document.getElementById('btn-' + correctOpt).classList.add('correct');
                }}
                
            }} else if (qType === "MCQ-M") {{
                const selectedArr = Array.from(selectedOptions).sort();
                const correctArr = correctOpt.split(',').sort();
                isCorrect = (selectedArr.join(',') === correctArr.join(','));
                
                // Color all correct ones green, and incorrectly selected ones red
                correctArr.forEach(l => document.getElementById('btn-' + l).classList.add('correct'));
                selectedArr.forEach(l => {{
                    if (!correctArr.includes(l)) {{
                        document.getElementById('btn-' + l).classList.add('incorrect');
                    }}
                }});
                
            }} else if (qType === "INT") {{
                const val = document.getElementById('int-input').value.trim();
                // Simple string match or float match
                if (val === correctOpt || parseFloat(val) === parseFloat(correctOpt)) {{
                    isCorrect = true;
                    document.getElementById('int-input').classList.add('correct');
                }} else {{
                    document.getElementById('int-input').classList.add('incorrect');
                    document.getElementById('int-input').value = val + " (Correct: " + correctOpt + ")";
                }}
            }}
            
            document.getElementById('solution').style.display = 'block';
            document.getElementById('nextBtn').style.display = 'inline-block';
            if (document.getElementById('submitBtn')) document.getElementById('submitBtn').style.display = 'none';
            
            window.location.href = "app://submit/" + (isCorrect ? "1" : "0");
        }}
        
        function nextQuestion() {{
            window.location.href = "app://next/1";
        }}
    </script>
</head>
<body>
    <div class="question">{content}</div>
    <div class="source-tag">Source: {source}</div>
    
    <div id="mcq-container" style="display: {mcq_display};">
        <button id="btn-A" class="option-btn" onclick="handleOptionClick('A')"><b>A)</b> {opt_a}</button>
        <button id="btn-B" class="option-btn" onclick="handleOptionClick('B')"><b>B)</b> {opt_b}</button>
        <button id="btn-C" class="option-btn" onclick="handleOptionClick('C')"><b>C)</b> {opt_c}</button>
        <button id="btn-D" class="option-btn" onclick="handleOptionClick('D')"><b>D)</b> {opt_d}</button>
    </div>
    
    <div id="int-container" style="display: {int_display};">
        <input type="text" id="int-input" class="int-input" placeholder="Type your answer here..." autocomplete="off">
    </div>
    
    <div style="display: {submit_btn_display};">
        <button id="submitBtn" class="action-btn" onclick="submitAnswer()">Submit Answer</button>
    </div>
    
    <div id="solution" class="solution">{solution}</div>
    
    <button id="nextBtn" class="action-btn" style="display: none; float: right;" onclick="nextQuestion()">Next Question ➔</button>
</body>
</html>
"""

class CustomWebPage(QWebEnginePage):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.submit_callback = None
        self.next_callback = None

    def acceptNavigationRequest(self, url, _type, isMainFrame):
        if url.scheme() == "app":
            if url.host() == "submit" and self.submit_callback:
                is_correct = (url.path() == "/1")
                self.submit_callback(is_correct)
            elif url.host() == "next" and self.next_callback:
                self.next_callback()
            return False
        return super().acceptNavigationRequest(url, _type, isMainFrame)

class JEEPracticeArena(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.current_question = None
        self.setup_ui()
        self.load_next_question()

    def setup_ui(self):
        self.setStyleSheet("background-color: #12100E;")
        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(0, 0, 0, 0)
        main_layout.setSpacing(0)

        # Header
        header_widget = QWidget()
        header_widget.setStyleSheet("background-color: #1A1714; padding: 20px; border-bottom: 1px solid #332D28;")
        header_layout = QHBoxLayout(header_widget)
        header_layout.setContentsMargins(30, 10, 30, 10)
        
        # Title and Badge Layout
        title_layout = QHBoxLayout()
        self.lbl_chapter = QLabel("Loading...")
        self.lbl_chapter.setFont(QFont("Inter", 18, QFont.Weight.Bold))
        self.lbl_chapter.setStyleSheet("color: #E8E6E3;")
        
        self.lbl_qtype = QLabel("[ MCQ ]")
        self.lbl_qtype.setFont(QFont("Inter", 12, QFont.Weight.Bold))
        self.lbl_qtype.setStyleSheet("color: #C5A059; background-color: transparent; margin-left: 10px;")
        
        title_layout.addWidget(self.lbl_chapter)
        title_layout.addWidget(self.lbl_qtype)
        title_layout.addStretch()
        
        self.lbl_elo = QLabel("ELO: 1000")
        self.lbl_elo.setFont(QFont("Inter", 16))
        self.lbl_elo.setStyleSheet("color: #C5A059;")
        self.lbl_elo.setAlignment(Qt.AlignmentFlag.AlignRight)
        
        header_layout.addLayout(title_layout)
        header_layout.addWidget(self.lbl_elo)
        main_layout.addWidget(header_widget)

        # WebEngine
        self.web_view = QWebEngineView()
        self.web_page = CustomWebPage(self.web_view)
        self.web_page.submit_callback = self.on_answer_submitted
        self.web_page.next_callback = self.load_next_question
        self.web_view.setPage(self.web_page)
        main_layout.addWidget(self.web_view, stretch=1)

    def load_next_question(self):
        self.current_question = get_question()
        if not self.current_question:
            self.lbl_chapter.setText("No Questions")
            self.web_view.setHtml("<h2 style='color:white; text-align:center;'>Database Empty</h2>")
            return

        q_type = self.current_question.get('q_type', 'MCQ')
        self.lbl_chapter.setText(self.current_question['chapter'])
        self.lbl_qtype.setText(f"[ {q_type} ]")
        self.lbl_elo.setText(f"Your ELO: {int(get_user_elo())} | Q-ELO: {int(self.current_question['difficulty_elo'])}")

        # Determine Layout Display
        mcq_display = "block" if q_type in ["MCQ", "MCQ-M"] else "none"
        int_display = "block" if q_type == "INT" else "none"
        submit_btn_display = "block" if q_type in ["MCQ-M", "INT"] else "none"

        html = HTML_TEMPLATE.format(
            content=self.current_question['text_latex'],
            opt_a=self.current_question['opt_a'],
            opt_b=self.current_question['opt_b'],
            opt_c=self.current_question['opt_c'],
            opt_d=self.current_question['opt_d'],
            correct_opt=self.current_question['correct_opt'],
            q_type=q_type,
            mcq_display=mcq_display,
            int_display=int_display,
            submit_btn_display=submit_btn_display,
            solution=self.current_question['solution_latex'] or "No solution provided.",
            source=self.current_question.get('source', 'Unknown Source')
        )
        self.web_view.setHtml(html)

    def on_answer_submitted(self, is_correct: bool):
        new_user_elo, _ = submit_answer(self.current_question['id'], is_correct)
        self.lbl_elo.setText(f"New ELO: {int(new_user_elo)} (was {int(get_user_elo())})")
