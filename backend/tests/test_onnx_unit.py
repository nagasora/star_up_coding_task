"""実モデルを用意せずトークン化とONNX入力・平均プーリングを検証する。"""

import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Dict, List

import numpy as np
import numpy.typing as npt
import pytest

from app.embedding.onnx import OnnxEmbedder


class RecordingSession:
    """隠れ状態を返し、渡された入力を保持するONNXセッション。"""

    def __init__(self, token_types: bool) -> None:
        """モデルごとに異なる入力名を用意する。"""
        self.names = ["input_ids", "attention_mask"]
        if token_types:
            self.names.append("token_type_ids")
        self.calls: List[Dict[str, npt.NDArray[np.int64]]] = []

    def get_inputs(self) -> List[SimpleNamespace]:
        """推論に必要な入力だけを宣言する。"""
        return [SimpleNamespace(name=name) for name in self.names]

    def run(self, outputs: Any, inputs: Dict[str, npt.NDArray[np.int64]]) -> List[Any]:
        """padを含むIDに依存した隠れ状態を返す。"""
        self.calls.append(inputs)
        ids = inputs["input_ids"]
        hidden = np.zeros((*ids.shape, 384), dtype=np.float32)
        hidden[:, :, 0] = ids
        hidden[:, :, 1] = 1
        return [hidden]


@pytest.mark.parametrize("token_types", [False, True])
def test_tokenizer_prefix_truncation_padding_inputs_and_masked_pooling(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    token_types: bool,
) -> None:
    """接頭辞・512上限・pad=1・必要入力・マスク付き正規化を保証する。"""
    directory = tmp_path / "onnx"
    directory.mkdir()
    (directory / "tokenizer.json").write_text(
        json.dumps(
            {
                "version": "1.0",
                "truncation": None,
                "padding": None,
                "added_tokens": [],
                "normalizer": None,
                "pre_tokenizer": {"type": "Whitespace"},
                "post_processor": None,
                "decoder": None,
                "model": {
                    "type": "WordLevel",
                    "unk_token": "[UNK]",
                    "vocab": {
                        "[UNK]": 0,
                        "<pad>": 1,
                        "query": 2,
                        "passage": 3,
                        ":": 4,
                        "a": 5,
                        "b": 6,
                    },
                },
            }
        )
    )
    session = RecordingSession(token_types)
    monkeypatch.setattr("app.embedding.onnx.ort.InferenceSession", lambda *args, **kwargs: session)
    embedder = OnnxEmbedder(str(tmp_path), batch_size=2)
    result = embedder.embed_passages(["a", "a b b", "a " * 1000])
    assert len(session.calls) == 2
    first = session.calls[0]
    assert set(first) == set(session.names)
    assert first["input_ids"][0].tolist() == [3, 4, 5, 1, 1]
    assert first["attention_mask"][0].tolist() == [1, 1, 1, 0, 0]
    if token_types:
        assert not first["token_type_ids"].any()
    assert session.calls[1]["input_ids"].shape == (1, 512)
    expected = np.zeros(384)
    expected[:2] = [4, 1]
    expected /= np.linalg.norm(expected)
    np.testing.assert_allclose(result[0], expected, atol=1e-7)
    np.testing.assert_allclose(np.linalg.norm(result, axis=1), [1, 1, 1], atol=1e-6)
    embedder.embed_query("a")
    assert session.calls[-1]["input_ids"][0, 0] == 2
    assert embedder.embed_passages([]) == []
