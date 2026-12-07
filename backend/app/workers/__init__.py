"""Background job processors."""

from app.workers.sizing import process_sizing_job
from app.workers.tryon import process_tryon_job

try:
    from app.workers.tagging import process_tagging_job
except ImportError:  # pragma: no cover
    process_tagging_job = None  # type: ignore[assignment]

try:
    from app.workers.taste_vector import process_taste_vector_job
except ImportError:  # pragma: no cover
    process_taste_vector_job = None  # type: ignore[assignment]

try:
    from app.workers.ingest import handle_ingest_message, run_ingest_job
except ImportError:  # pragma: no cover
    handle_ingest_message = None  # type: ignore[assignment]
    run_ingest_job = None  # type: ignore[assignment]

try:
    from app.workers.notify import handle_notify_message, process_notify_job
except ImportError:  # pragma: no cover
    handle_notify_message = None  # type: ignore[assignment]
    process_notify_job = None  # type: ignore[assignment]

try:
    from app.workers.privacy import handle_privacy_message, process_privacy_job
except ImportError:  # pragma: no cover
    handle_privacy_message = None  # type: ignore[assignment]
    process_privacy_job = None  # type: ignore[assignment]

__all__ = [
    "process_sizing_job",
    "process_tryon_job",
    "process_tagging_job",
    "process_taste_vector_job",
    "handle_ingest_message",
    "run_ingest_job",
    "process_notify_job",
    "handle_notify_message",
    "process_privacy_job",
    "handle_privacy_message",
]
