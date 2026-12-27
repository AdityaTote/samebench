import hashlib
from collections.abc import Sequence
from pathlib import Path
from typing import Protocol, cast

import numpy as np
import onnxruntime as ort  # pyright: ignore[reportMissingTypeStubs]
from numpy.typing import NDArray
from tokenizers import Tokenizer

MODEL_VERSION = "multilingual-e5-small@614241f622f53c4eeff9890bdc4f31cfecc418b3"
MODEL_FILES = {
    "model.onnx": "ca456c06b3a9505ddfd9131408916dd79290368331e7d76bb621f1cba6bc8665",
    "tokenizer.json": "0b44a9d7b51c3c62626640cda0e2c2f70fdacdc25bbbd68038369d14ebdf4c39",
}


class InputNode(Protocol):
    name: str


class InferenceSession(Protocol):
    def get_inputs(self) -> Sequence[InputNode]: ...

    def run(
        self, output_names: list[str], input_feed: dict[str, NDArray[np.int64]]
    ) -> Sequence[object]: ...


class SemanticWindows:
    def __init__(self, directory: Path) -> None:
        for name, expected in MODEL_FILES.items():
            with (directory / name).open("rb") as asset:
                if hashlib.file_digest(asset, "sha256").hexdigest() != expected:
                    raise ValueError("Unexpected semantic model artifact")
        self.tokenizer = Tokenizer.from_file(str(directory / "tokenizer.json"))
        self.tokenizer.enable_truncation(max_length=192)  # pyright: ignore[reportUnknownMemberType]
        self.tokenizer.enable_padding(pad_id=1, pad_token="<pad>")  # pyright: ignore[reportUnknownMemberType]
        options = ort.SessionOptions()  # pyright: ignore[reportUnknownMemberType, reportUnknownVariableType]
        options.intra_op_num_threads = 1
        options.inter_op_num_threads = 1
        self.session = cast(
            InferenceSession,
            ort.InferenceSession(
                str(directory / "model.onnx"),
                sess_options=options,  # pyright: ignore[reportUnknownArgumentType]
                providers=["CPUExecutionProvider"],
            ),
        )
        self.inputs = {node.name for node in self.session.get_inputs()}

    def differences(self, windows: list[str]) -> list[float]:
        vectors: list[NDArray[np.float32]] = []
        for start in range(0, len(windows), 8):
            batch = self.tokenizer.encode_batch(
                [f"passage: {item}" for item in windows[start : start + 8]]
            )
            mask = np.asarray([item.attention_mask for item in batch], dtype=np.int64)
            feed = {
                "input_ids": np.asarray([item.ids for item in batch], dtype=np.int64),
                "attention_mask": mask,
            }
            if "token_type_ids" in self.inputs:
                feed["token_type_ids"] = np.asarray(
                    [item.type_ids for item in batch], dtype=np.int64
                )
            outputs = self.session.run(["last_hidden_state"], feed)
            hidden = cast(NDArray[np.float32], outputs[0])
            pooled = (hidden * mask[:, :, None]).sum(axis=1) / mask.sum(axis=1)[:, None]
            norms = np.linalg.norm(pooled, axis=1)
            if not np.isfinite(norms).all() or (norms <= 0).any():
                raise ValueError("Invalid segmentation embeddings")
            vectors.extend(np.asarray(pooled / norms[:, None], dtype=np.float32))
        return [1 - float(left @ right) for left, right in zip(vectors, vectors[1:])]
