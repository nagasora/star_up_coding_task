"""推論方式に依存しない埋め込み契約。"""

from typing import List, Protocol


class Embedder(Protocol):
    """クエリと記事を同じベクトル空間へ変換する。"""

    @property
    def model_name(self) -> str:
        """モデル名と版を返す。"""
        ...

    def embed_query(self, text: str) -> List[float]:
        """検索語をベクトルへ変換する。"""
        ...

    def embed_passages(self, texts: List[str]) -> List[List[float]]:
        """複数の結合本文をベクトルへ変換する。"""
        ...
