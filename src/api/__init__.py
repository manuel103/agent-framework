"""HTTP API for the autonomous CI repair system.

Multi-tenant schema, single-tenant auth for MVP. The FastAPI app exposes
projects + runs over REST; the background task module runs the Phase 5
pipeline and persists per-step results back to the database.
"""
