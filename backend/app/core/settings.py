"""起動時の環境設定。"""

from pydantic_settings import BaseSettings, SettingsConfigDict

MODEL_REPOSITORY = "intfloat/multilingual-e5-small"
MODEL_REVISION = "614241f622f53c4eeff9890bdc4f31cfecc418b3"
MODEL_NAME = f"{MODEL_REPOSITORY}@{MODEL_REVISION}"


class Settings(BaseSettings):
    """環境変数を読み、単独起動にも既定値を提供する。"""

    model_config = SettingsConfigDict(extra="ignore")
    database_url: str = "postgresql+psycopg://techinsight:techinsight@db:5432/techinsight"
    model_dir: str = "/opt/model"
    csv_path: str = "/data/articles.csv"
    embedding_batch_size: int = 32
    log_level: str = "INFO"
