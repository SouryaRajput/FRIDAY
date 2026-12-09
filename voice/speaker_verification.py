import os
import numpy as np

# Apply compatibility shim immediately upon module import so that SpeechBrain
# never crashes on torch.amp.custom_fwd across all PyTorch versions
try:
    import torch
    if hasattr(torch, "amp") and not hasattr(torch.amp, "custom_fwd"):
        if hasattr(torch, "cuda") and hasattr(torch.cuda, "amp") and hasattr(torch.cuda.amp, "custom_fwd"):
            def _shim_custom_fwd(*args, **kwargs):
                kwargs.pop("device_type", None)
                return torch.cuda.amp.custom_fwd(*args, **kwargs)
            def _shim_custom_bwd(*args, **kwargs):
                kwargs.pop("device_type", None)
                return torch.cuda.amp.custom_bwd(*args, **kwargs)
            torch.amp.custom_fwd = _shim_custom_fwd
            torch.amp.custom_bwd = _shim_custom_bwd
        else:
            def _noop_decorator(f=None, **kwargs):
                if f is not None:
                    return f
                return lambda fn: fn
            torch.amp.custom_fwd = _noop_decorator
            torch.amp.custom_bwd = _noop_decorator
except Exception:
    pass


class SpeakerVerification:
    def __init__(self):
        # We will load the model lazily to avoid blocking startup
        self.classifier = None
        self.device = "cpu"  # Default to CPU, override if CUDA available
        self._load_failed = False
        self._loading = False
        
    def _load_model(self):
        if self._load_failed or self._loading:
            return False
        if self.classifier is not None:
            return True
            
        self._loading = True
        try:
            import torch
            from speechbrain.inference.speaker import EncoderClassifier
            
            self.device = "cuda" if torch.cuda.is_available() else "cpu"
            
            save_dir = os.path.abspath("models/spkrec-ecapa-voxceleb")
            
            # Check if the model is already downloaded locally
            if os.path.exists(os.path.join(save_dir, "embedding_model.ckpt")):
                print("[Voice] Loading ECAPA-TDNN Speaker Verification Model (cached)...")
            else:
                print("[Voice] Downloading ECAPA-TDNN model (83MB, first time only)...")
                
            self.classifier = EncoderClassifier.from_hparams(
                source="speechbrain/spkrec-ecapa-voxceleb", 
                savedir=save_dir, 
                run_opts={"device": self.device}
            )
            print("[Voice] ✅ Speaker Verification Model Loaded.")
            self._loading = False
            return True
            
        except Exception as e:
            print(f"[Voice] ⚠️ Speaker Verification unavailable: {e}")
            print("[Voice] ⚠️ FRIDAY will continue WITHOUT speaker lock. All voices will be accepted.")
            self._load_failed = True
            self._loading = False
            return False

    def compute_embedding(self, audio_np: np.ndarray):
        """
        Computes a speaker embedding from a 16kHz float32 audio numpy array.
        Returns a 1D numpy array embedding, or None if model is unavailable.
        """
        if not self._load_model():
            return None
        
        import torch
        
        # Convert to tensor and add batch dimension
        wavs = torch.from_numpy(audio_np).float().to(self.device).unsqueeze(0)
        
        with torch.no_grad():
            embeddings = self.classifier.encode_batch(wavs)
            
        # Shape is (1, 1, 192), squeeze to 1D
        return embeddings.squeeze().cpu().numpy()

    def compute_similarity(self, emb1, emb2) -> float:
        """
        Computes Cosine Similarity between two embeddings.
        Returns a float between -1.0 and 1.0. Higher is more similar.
        """
        if emb1 is None or emb2 is None:
            return 1.0  # If verification is unavailable, assume same speaker
            
        dot = np.dot(emb1, emb2)
        norm1 = np.linalg.norm(emb1)
        norm2 = np.linalg.norm(emb2)
        
        if norm1 == 0 or norm2 == 0:
            return 0.0
            
        return dot / (norm1 * norm2)

# Singleton instance
speaker_verifier = SpeakerVerification()
