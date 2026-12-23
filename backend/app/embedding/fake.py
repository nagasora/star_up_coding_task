"""外部ファイル不要の決定的なテスト用埋め込み。"""

import hashlib
import math
from typing import List


class FakeEmbedder:
    """同じ文字列から必ず同じ単位ベクトルを返す。"""

    model_name = "fake-e5@1"

    def __init__(self) -> None:
        """再計算をテストするため呼出し件数を保持する。"""
        self.passage_count = 0

    def _vector(self, text: str) -> List[float]:
        """文字列のハッシュ列を384次元へ変換する。"""
        raw = hashlib.shake_256(text.encode("utf-8")).digest(384)
        values = [float(value) - 127.5 for value in raw]
        norm = math.sqrt(sum(value * value for value in values))
        return [value / norm for value in values]

    def embed_query(self, text: str) -> List[float]:
        """検索用接頭辞を付ける。"""
        return self._vector("query: " + text)

    def embed_passages(self, texts: List[str]) -> List[List[float]]:
        """記事用接頭辞を付け、呼出し件数を数える。"""
        self.passage_count += len(texts)
        return [self._vector("passage: " + text) for text in texts]
