"""DB やモデルを読み込まず OpenAPI を出力する。"""

import json
import sys

from app.main import create_app


def main() -> None:
    """JSON 以外を標準出力へ混ぜず API 定義を出力する。"""
    json.dump(create_app().openapi(), sys.stdout, ensure_ascii=False, indent=2)
    sys.stdout.write("\n")


if __name__ == "__main__":
    main()
