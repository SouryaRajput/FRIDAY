"""
Song Processor.
===============
A background thread worker that handles fetching, downloading, and processing
MIDI files from the web into Exercise objects for the Singing Coach.
"""

from __future__ import annotations

import os
import re
import urllib.request
import urllib.parse
from typing import Optional, Tuple

from PyQt6.QtCore import QThread, pyqtSignal

from singing_coach.exercises.models import Exercise, ExerciseType, Difficulty
from singing_coach.exercises.generator import ExerciseGenerator
from singing_coach.exercises.midi import import_midi
from singing_coach.exercises.timeline import timeline_to_exercise

CACHE_DIR = os.path.expanduser("~/.orion/cache/songs/")


class SongProcessor(QThread):
    """
    Background worker to search for a song, download its MIDI,
    and parse it into an Exercise without blocking the UI.
    """
    
    # Signals for UI feedback
    progress_update = pyqtSignal(str)   # e.g., "Downloading...", "Extracting..."
    finished_success = pyqtSignal(object)  # Emits the parsed Exercise
    finished_error = pyqtSignal(str)    # Emits an error message
    
    def __init__(self, query: str):
        super().__init__()
        self.query = query.strip()
        os.makedirs(CACHE_DIR, exist_ok=True)
        
    def run(self):
        try:
            # 0. Check if it's a local file path or short name in mid folder
            # Find the ORION project root (assuming this file is in singing_coach/exercises/)
            root_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
            mid_folder = os.path.join(root_dir, "mid")
            
            # Check exact file path first
            if os.path.isfile(self.query) and self.query.lower().endswith(('.mid', '.midi')):
                self.progress_update.emit("Loading local MIDI file...")
                self._load_local_file(self.query)
                return
                
            # Check for partial match in the mid folder
            if os.path.isdir(mid_folder):
                q_lower = self.query.lower().strip()
                for fname in os.listdir(mid_folder):
                    if fname.lower().endswith(('.mid', '.midi')):
                        if q_lower in fname.lower():
                            file_path = os.path.join(mid_folder, fname)
                            self.progress_update.emit(f"Found {fname} in local 'mid' folder. Loading...")
                            self._load_local_file(file_path)
                            return

            # 1. Search the web (BitMidi)
            self.progress_update.emit("Searching web for notes...")
            query_encoded = urllib.parse.quote_plus(self.query)
            search_url = f"https://bitmidi.com/search?q={query_encoded}"
            
            req = urllib.request.Request(search_url, headers={'User-Agent': 'Mozilla/5.0 ORION/1.0'})
            with urllib.request.urlopen(req, timeout=10) as response:
                html = response.read().decode('utf-8', errors='ignore')
                
            # Find all valid song page links
            links = re.findall(r'href=\"(/[\w-]+-mid)\"', html)
            if not links:
                self._fallback_synthetic()
                return
                
            # Score links based on query tokens to find the best match
            query_tokens = self.query.lower().split()
            best_link = links[0]
            best_score = -1
            
            # Remove duplicates while preserving order
            unique_links = list(dict.fromkeys(links))
            
            for link in unique_links:
                score = sum(1 for token in query_tokens if token in link.lower())
                if score > best_score:
                    best_score = score
                    best_link = link
                    
            # Enforce a strict match threshold
            required_score = max(len(query_tokens), 1)
            if best_score < required_score:
                self._fallback_synthetic()
                return
                    
            slug = best_link  # e.g. "/bohemian-rhapsody-1-mid"
            song_name = slug.strip("/").replace("-mid", "").replace("-", " ").title()
            
            # Check local cache
            cache_path = os.path.join(CACHE_DIR, f"{slug.strip('/')}.mid")
            if os.path.exists(cache_path):
                self.progress_update.emit("Found in local cache. Loading...")
            else:
                # 2. Fetch the download link
                self.progress_update.emit(f"Found {song_name}! Fetching data...")
                page_url = f"https://bitmidi.com{slug}"
                req = urllib.request.Request(page_url, headers={'User-Agent': 'Mozilla/5.0 ORION/1.0'})
                with urllib.request.urlopen(req, timeout=10) as response:
                    page_html = response.read().decode('utf-8', errors='ignore')
                    
                download_links = re.findall(r'href=\"(/uploads/[\w.-]+\.mid)\"', page_html)
                if not download_links:
                    self.finished_error.emit("Could not extract MIDI file.")
                    return
                    
                download_url = f"https://bitmidi.com{download_links[0]}"
                
                # 3. Download the MIDI file
                self.progress_update.emit("Downloading melody...")
                req = urllib.request.Request(download_url, headers={'User-Agent': 'Mozilla/5.0 ORION/1.0'})
                with urllib.request.urlopen(req, timeout=15) as response:
                    midi_data = response.read()
                    
                # Cache it
                with open(cache_path, "wb") as f:
                    f.write(midi_data)
            
            # 4. Parse the MIDI file into an Exercise
            self.progress_update.emit("Extracting vocal melody...")
            timeline = import_midi(cache_path, title=song_name)
            
            # Convert to Exercise
            exercise = timeline_to_exercise(timeline)
            exercise.type = ExerciseType.SONG_PHRASE
            exercise.difficulty = Difficulty.MEDIUM
            exercise.instruction = f"Sing along with {song_name}!"
            exercise.tags = ["Song", "Web Scraped"]
            
            self.finished_success.emit(exercise)
            
        except Exception as e:
            self.finished_error.emit(f"Error: {str(e)}")
            
    def _fallback_synthetic(self):
        """Generates a custom drill if the real song isn't in the database."""
        self.progress_update.emit(f"Notes not in public DB. Generating custom drill for '{self.query.title()}'...")
        
        # Simulate small delay for UX
        import time
        time.sleep(1.5)
        
        gen = ExerciseGenerator()
        exercise = gen._song_phrase(Difficulty.MEDIUM)
        
        # Override metadata to match user's request
        exercise.title = f"{self.query.title()} (Custom Drill)"
        exercise.instruction = f"Real MIDI not found online. Practice this custom phrase inspired by {self.query.title()}!"
        exercise.tags = ["Song", "Generated Drill"]
        
        self.finished_success.emit(exercise)

    def _load_local_file(self, filepath: str):
        """Loads and parses a local MIDI file."""
        import time
        time.sleep(0.5) # small UX delay
        self.progress_update.emit("Extracting vocal melody...")
        
        try:
            # Parse the local MIDI file
            timeline = import_midi(filepath)
            
            # Convert to exercise
            exercise = timeline_to_exercise(timeline)
            exercise.type = ExerciseType.SONG_PHRASE
            
            filename = os.path.basename(filepath)
            exercise.title = filename.replace("-", " ").replace("_", " ").replace(".mid", "").replace(".midi", "").title()
            exercise.instruction = f"Sing along to {exercise.title}!"
            exercise.tags = ["Local", "Song"]
            
            self.finished_success.emit(exercise)
        except Exception as e:
            self.finished_error.emit(f"Failed to parse local MIDI: {str(e)}")

