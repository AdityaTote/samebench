"""Pinned multilingual E5 Base CPU encoder shared by Index and Tutor."""

import asyncio
import hashlib
from pathlib import Path
from threading import Lock

import numpy as np
import onnxruntime as ort
from tokenizers import Tokenizer

PROFILE = "multilingual-e5-base:768:search:v1"
MODEL_FILES = {
    "model.onnx": "2523551878658b305550d8759443822dbfda9ed9c8012ef2c354ba2c5b9de503",
    "tokenizer.json": "62c24cdc13d4c9952d63718d6c9fa4c287974249e16b7ade6d5a85e7bbb75626",
}


class E5:
    def __init__(self, directory: Path) -> None:
        for name, expected in MODEL_FILES.items():
            with (directory / name).open("rb") as asset:
                if hashlib.file_digest(asset, "sha256").hexdigest() != expected:
                    raise ValueError("Unexpected retrieval model artifact")
        self.tokenizer = Tokenizer.from_file(str(directory / "tokenizer.json"))
        self.tokenizer.enable_truncation(max_length=512)
        self.tokenizer.enable_padding(pad_id=1, pad_token="<pad>")
        options = ort.SessionOptions()
        options.intra_op_num_threads = 1
        options.inter_op_num_threads = 1
        self.session = ort.InferenceSession(
            str(directory / "model.onnx"), sess_options=options, providers=["CPUExecutionProvider"]
        )
        self.inputs = {node.name for node in self.session.get_inputs()}
        self.lock = Lock()

    def encode(self, text: str) -> list[float]:
        with self.lock:
            item = self.tokenizer.encode(text)
            mask = np.asarray([item.attention_mask], dtype=np.int64)
            feed = {
                "input_ids": np.asarray([item.ids], dtype=np.int64),
                "attention_mask": mask,
            }
            if "token_type_ids" in self.inputs:
                feed["token_type_ids"] = np.asarray([item.type_ids], dtype=np.int64)
            hidden = self.session.run(["last_hidden_state"], feed)[0]
            pooled = (hidden * mask[:, :, None]).sum(axis=1) / mask.sum(axis=1)[:, None]
            norm = np.linalg.norm(pooled)
            if pooled.shape != (1, 768) or not np.isfinite(pooled).all() or norm <= 0:
                raise ValueError("Invalid retrieval embedding")
            return (pooled[0] / norm).tolist()

    async def passage(self, text: str) -> list[float]:
        return await asyncio.to_thread(self.encode, f"passage: {text}")

    async def query(self, text: str) -> list[float]:
        return await asyncio.to_thread(self.encode, f"query: {text}")
