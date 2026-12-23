"""固定版 E5 のローカル ONNX 推論。"""

import logging
from pathlib import Path
from typing import List

import numpy as np
import onnxruntime as ort
from tokenizers import Padding, Tokenizer, Truncation

from app.core.errors import unavailable
from app.core.settings import MODEL_NAME

ort.disable_telemetry_events()
logger = logging.getLogger(__name__)


class OnnxEmbedder:
    """トークン化・平均プーリング・正規化を行う。"""

    model_name = MODEL_NAME

    def __init__(self, model_dir: str, batch_size: int = 32) -> None:
        """保存済みの二つのファイルだけを読み込む。"""
        if batch_size < 1:
            raise ValueError("バッチ件数は1以上にしてください。")
        directory = Path(model_dir) / "onnx"
        tokenizer = Tokenizer.from_file(str(directory / "tokenizer.json"))
        tokenizer.truncation = Truncation(max_length=512)
        tokenizer.padding = Padding(pad_id=1, pad_token="<pad>")
        self.tokenizer = tokenizer.compile()
        self.session = ort.InferenceSession(
            str(directory / "model.onnx"), providers=["CPUExecutionProvider"]
        )
        self.input_names = {item.name for item in self.session.get_inputs()}
        self.batch_size = batch_size

    def _infer(self, texts: List[str]) -> List[List[float]]:
        """必要な入力だけを渡し、attention mask でパディングを除く。"""
        vectors: List[List[float]] = []
        for start in range(0, len(texts), self.batch_size):
            tokens = self.tokenizer.encode_batch(texts[start : start + self.batch_size])
            ids = np.asarray([token.ids for token in tokens], dtype=np.int64)
            mask = np.asarray([token.attention_mask for token in tokens], dtype=np.int64)
            inputs = {
                "input_ids": ids,
                "attention_mask": mask,
                "token_type_ids": np.zeros_like(ids),
            }
            output = np.asarray(
                self.session.run(
                    None, {key: value for key, value in inputs.items() if key in self.input_names}
                )[0]
            )
            weights = mask[..., None].astype(np.float32)
            pooled = (output * weights).sum(axis=1) / weights.sum(axis=1).clip(min=1)
            norms = np.linalg.norm(pooled, axis=1, keepdims=True)
            if (norms < 1e-12).any():
                raise ValueError("モデルの出力がゼロベクトルです。")
            normalized = pooled / norms
            if normalized.shape != (len(tokens), 384) or not np.isfinite(normalized).all():
                raise ValueError("モデルの出力が384次元の有限値ではありません。")
            vectors.extend(normalized.tolist())
        return vectors

    def _embed(self, texts: List[str]) -> List[List[float]]:
        """推論中のモデル障害をサービス利用不可として扱う。"""
        try:
            return self._infer(texts)
        except Exception as exc:
            logger.exception("埋め込みモデルの推論に失敗しました。")
            raise unavailable() from exc

    def embed_query(self, text: str) -> List[float]:
        """検索語の接頭辞を付ける。"""
        return self._embed(["query: " + text])[0]

    def embed_passages(self, texts: List[str]) -> List[List[float]]:
        """記事の接頭辞を付けてまとめて計算する。"""
        return self._embed(["passage: " + text for text in texts])
