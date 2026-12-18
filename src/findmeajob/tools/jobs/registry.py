"""Central registry for Scout job sources."""

from findmeajob.tools.jobs.sources import Source, SOURCES as _LEGACY_SOURCES

# Re-export the built-in tuple; extend by passing extras into search_job_batches.
SOURCES = _LEGACY_SOURCES

__all__ = ["Source", "SOURCES"]