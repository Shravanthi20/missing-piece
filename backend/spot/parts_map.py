from typing import List, Optional
from sqlalchemy.orm import Session

from database import SessionLocal
from models import JobPart


def parts_for_job(job_type: str, db: Optional[Session] = None) -> List[str]:
    """Read the job_parts table and return the part categories a job needs."""
    own_session = db is None
    session = db or SessionLocal()
    try:
        rows = (
            session.query(JobPart)
            .filter(JobPart.job_type.ilike(job_type.strip()))
            .all()
        )
        categories: List[str] = []
        for row in rows:
            for _ in range(max(1, row.qty)):
                if row.part_category not in categories:
                    categories.append(row.part_category)
        return categories
    finally:
        if own_session:
            session.close()
