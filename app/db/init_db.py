from app.models import ImageProcessingJob, Upload
from app.models.base import Base

__all__ = ["ImageProcessingJob", "Upload"]


def init_db() -> None:
    from app.db.session import engine

    Base.metadata.create_all(bind=engine)


if __name__ == "__main__":
    init_db()
