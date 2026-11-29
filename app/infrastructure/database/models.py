from datetime import datetime
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import BigInteger, Boolean, CheckConstraint, DateTime, ForeignKey, ForeignKeyConstraint, Index, Integer, LargeBinary, String, Text, UniqueConstraint, func, text
from sqlalchemy.dialects.postgresql import JSONB, UUID as PGUUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship

from app.domain.sources import Source


class Base(DeclarativeBase):
    pass


class SourceModel(Base):
    __tablename__ = "sources"

    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    filename: Mapped[str] = mapped_column(String(500), nullable=False)
    mime_type: Mapped[str] = mapped_column(String(100), nullable=False)
    storage_path: Mapped[str] = mapped_column(String(1000), nullable=False)
    size_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False)
    status: Mapped[str] = mapped_column(String(50), nullable=False, default="STORED")
    book_title: Mapped[str | None] = mapped_column(String(500), nullable=True)
    book_description: Mapped[str | None] = mapped_column(Text, nullable=True)
    content_sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    gemini_file_name: Mapped[str | None] = mapped_column(String(500), nullable=True)
    gemini_file_uri: Mapped[str | None] = mapped_column(String(2000), nullable=True)
    gemini_file_mime_type: Mapped[str | None] = mapped_column(String(100), nullable=True)
    gemini_file_source_sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)
    # file_payload is loaded by default for safety. Read-only list
    # views that never need the binary payload should apply
    # .options(defer(SourceModel.file_payload)) explicitly.
    file_payload: Mapped[bytes | None] = mapped_column(LargeBinary, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    knowledge_units: Mapped[list["KnowledgeUnitModel"]] = relationship(back_populates="source", cascade="all, delete-orphan")
    topics: Mapped[list["TopicModel"]] = relationship(back_populates="source", cascade="all, delete-orphan")
    discovery_jobs: Mapped[list["DiscoveryJobModel"]] = relationship(back_populates="source", cascade="all, delete-orphan")
    book_map_sections: Mapped[list["BookMapSectionModel"]] = relationship(back_populates="source", cascade="all, delete-orphan")
    production_jobs: Mapped[list["ProductionJobModel"]] = relationship(back_populates="source", cascade="all, delete-orphan")

    def ensure_file_on_disk(self) -> Path:
        """Guarantee that the source PDF exists on ephemeral local storage."""
        path = Path(self.storage_path)
        if not path.is_file():
            if self.file_payload is None:
                raise FileNotFoundError(
                    f"Source file is missing from disk and has no database backup: {self.storage_path}"
                )
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(self.file_payload)
        return path

    def to_domain(self) -> Source:
        from app.domain.sources import SourceStatus
        return Source(
            id=self.id,
            filename=self.filename,
            mime_type=self.mime_type,
            storage_path=self.storage_path,
            size_bytes=self.size_bytes,
            status=SourceStatus(self.status),
            created_at=self.created_at,
            content_sha256=self.content_sha256,
            gemini_file_name=self.gemini_file_name,
            gemini_file_uri=self.gemini_file_uri,
            gemini_file_mime_type=self.gemini_file_mime_type,
            gemini_file_source_sha256=self.gemini_file_source_sha256,
        )


class TopicModel(Base):
    __tablename__ = "topics"
    __table_args__ = (UniqueConstraint("source_id", "position", name="uq_topics_source_position"),)

    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    source_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), ForeignKey("sources.id", ondelete="CASCADE"), nullable=False)
    position: Mapped[int] = mapped_column(Integer, nullable=False)
    title: Mapped[str] = mapped_column(String(500), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    source_reference: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    page_start: Mapped[int | None] = mapped_column(Integer, nullable=True)
    page_end: Mapped[int | None] = mapped_column(Integer, nullable=True)
    discovery_status: Mapped[str] = mapped_column(String(30), nullable=False, default="PENDING")
    discovery_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    source: Mapped[SourceModel] = relationship(back_populates="topics")
    knowledge_units: Mapped[list["KnowledgeUnitModel"]] = relationship(back_populates="topic")
    chunks: Mapped[list["DiscoveryChunkModel"]] = relationship(back_populates="topic", cascade="all, delete-orphan")


class KnowledgeUnitModel(Base):
    __tablename__ = "knowledge_units"
    __table_args__ = (UniqueConstraint("source_id", "position", name="uq_knowledge_units_source_position"),)

    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    source_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), ForeignKey("sources.id", ondelete="CASCADE"), nullable=False)
    topic_id: Mapped[UUID | None] = mapped_column(PGUUID(as_uuid=True), ForeignKey("topics.id", ondelete="SET NULL"), nullable=True)
    position: Mapped[int] = mapped_column(Integer, nullable=False)
    title: Mapped[str] = mapped_column(String(500), nullable=False)
    kind: Mapped[str | None] = mapped_column(String(200), nullable=True)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    original_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    source_reference: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    discovery_page_start: Mapped[int | None] = mapped_column(Integer, nullable=True)
    discovery_page_end: Mapped[int | None] = mapped_column(Integer, nullable=True)
    discovery_chunk_index: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    source: Mapped[SourceModel] = relationship(back_populates="knowledge_units")
    topic: Mapped[TopicModel | None] = relationship(back_populates="knowledge_units")
    posts: Mapped[list["PostModel"]] = relationship(back_populates="knowledge_unit", cascade="all, delete-orphan")
    publications: Mapped[list["PublicationModel"]] = relationship(back_populates="knowledge_unit", cascade="save-update, merge")


class PostModel(Base):
    __tablename__ = "posts"
    __table_args__ = (UniqueConstraint("production_job_id", "knowledge_unit_id", name="uq_posts_job_knowledge_unit"), UniqueConstraint("visual_artifact_id", name="uq_posts_visual_artifact_id"),)

    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    knowledge_unit_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), ForeignKey("knowledge_units.id", ondelete="RESTRICT"), nullable=False)
    production_job_id: Mapped[UUID | None] = mapped_column(PGUUID(as_uuid=True), ForeignKey("production_jobs.id", ondelete="SET NULL"), nullable=True)
    visual_artifact_id: Mapped[UUID | None] = mapped_column(PGUUID(as_uuid=True), ForeignKey("artifacts.id", ondelete="SET NULL"), nullable=True)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(30), nullable=False, default="DRAFT")
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    review_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now())
    knowledge_unit: Mapped[KnowledgeUnitModel] = relationship(back_populates="posts")
    publications: Mapped[list["PublicationModel"]] = relationship(back_populates="post", cascade="save-update, merge")


class ProductionClaimModel(Base):
    """Durable user intent and HTTP replay identity, independent from execution."""

    __tablename__ = "production_claims"
    __table_args__ = (UniqueConstraint("idempotency_key", name="uq_production_claims_idempotency_key"),)

    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    source_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), ForeignKey("sources.id", ondelete="CASCADE"), nullable=False)
    scope: Mapped[str] = mapped_column(String(30), nullable=False)
    idempotency_key: Mapped[str | None] = mapped_column(String(100), nullable=True)
    request_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    request_payload: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    job: Mapped["ProductionJobModel | None"] = relationship(back_populates="claim", uselist=False)


class ProductionJobModel(Base):
    __tablename__ = "production_jobs"
    __table_args__ = (UniqueConstraint("claim_id", name="uq_production_jobs_claim_id"),)

    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    claim_id: Mapped[UUID | None] = mapped_column(PGUUID(as_uuid=True), ForeignKey("production_claims.id", ondelete="SET NULL"), nullable=True, index=True)
    source_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), ForeignKey("sources.id", ondelete="CASCADE"), nullable=False)
    scope: Mapped[str] = mapped_column(String(30), nullable=False)
    status: Mapped[str] = mapped_column(String(30), nullable=False, default="QUEUED")
    total_items: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    completed_items: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    failed_items: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    current_item_id: Mapped[UUID | None] = mapped_column(PGUUID(as_uuid=True), nullable=True)
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    error_code: Mapped[str | None] = mapped_column(String(80), nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now())
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    editorial_prompt_key: Mapped[str | None] = mapped_column(String(200), nullable=True)
    editorial_prompt_version: Mapped[int | None] = mapped_column(Integer, nullable=True)
    editorial_prompt_body: Mapped[str | None] = mapped_column(Text, nullable=True)
    resolved_context: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    source: Mapped[SourceModel] = relationship(back_populates="production_jobs")
    claim: Mapped[ProductionClaimModel | None] = relationship(back_populates="job")
    items: Mapped[list["ProductionJobItemModel"]] = relationship(back_populates="job", cascade="all, delete-orphan")


class ProductionJobItemModel(Base):
    __tablename__ = "production_job_items"
    __table_args__ = (
        UniqueConstraint("job_id", "knowledge_unit_id", name="uq_production_job_items_job_knowledge_unit"),
        UniqueConstraint("job_id", "position", name="uq_production_job_items_job_position"),
        CheckConstraint(
            "(provider_name IS NULL AND provider_operation_name IS NULL AND provider_operation_status IS NULL) "
            "OR (provider_name IS NOT NULL AND provider_operation_name IS NOT NULL "
            "AND provider_operation_status IN ('SUBMITTED', 'RUNNING', 'SUCCEEDED', 'FAILED'))",
            name="ck_production_job_items_provider_operation_state",
        ),
    )

    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    job_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), ForeignKey("production_jobs.id", ondelete="CASCADE"), nullable=False)
    knowledge_unit_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), ForeignKey("knowledge_units.id", ondelete="RESTRICT"), nullable=False)
    position: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(30), nullable=False, default="PENDING")
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    provider_name: Mapped[str | None] = mapped_column(String(100), nullable=True)
    provider_operation_name: Mapped[str | None] = mapped_column(String(500), nullable=True)
    provider_operation_status: Mapped[str | None] = mapped_column(String(30), nullable=True)
    provider_operation_updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    error_code: Mapped[str | None] = mapped_column(String(80), nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    post_id: Mapped[UUID | None] = mapped_column(PGUUID(as_uuid=True), ForeignKey("posts.id", ondelete="RESTRICT"), nullable=True)
    artifact_id: Mapped[UUID | None] = mapped_column(PGUUID(as_uuid=True), ForeignKey("artifacts.id", ondelete="RESTRICT"), nullable=True, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now())
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    job: Mapped[ProductionJobModel] = relationship(back_populates="items")
    knowledge_unit: Mapped[KnowledgeUnitModel] = relationship()
    post: Mapped[PostModel | None] = relationship()


class ArtifactModel(Base):
    __tablename__ = "artifacts"
    __table_args__ = (
        UniqueConstraint("post_id", name="uq_artifacts_post_id"),
        Index(
            "uq_artifacts_job_source_kind",
            "production_job_id",
            "source_knowledge_unit_id",
            "kind",
            unique=True,
            postgresql_where=text("production_job_id IS NOT NULL"),
        ),
        CheckConstraint(
            "kind IN ('POST', 'TEXT', 'IMAGE', 'VIDEO', 'AUDIO', 'QUIZ', 'DOCUMENT', 'ANIMATION', 'VOICE', 'VIDEO_NOTE', 'STICKER')",
            name="ck_artifacts_kind",
        ),
        CheckConstraint(
            "status IN ('AVAILABLE', 'FAILED', 'ARCHIVED')",
            name="ck_artifacts_status",
        ),
        CheckConstraint(
            "kind <> 'POST' OR post_id IS NOT NULL",
            name="ck_artifacts_post_reference",
        ),
        CheckConstraint(
            "review_status IS NULL OR review_status IN ('DRAFT', 'APPROVED', 'REJECTED')",
            name="ck_artifacts_review_status",
        ),
    )

    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    source_knowledge_unit_id: Mapped[UUID] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("knowledge_units.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    kind: Mapped[str] = mapped_column(String(30), nullable=False)
    status: Mapped[str] = mapped_column(String(30), nullable=False, default="AVAILABLE")
    post_id: Mapped[UUID | None] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("posts.id", ondelete="RESTRICT"),
        nullable=True,
    )
    content: Mapped[str | None] = mapped_column(Text, nullable=True)
    storage_uri: Mapped[str | None] = mapped_column(String(2000), nullable=True)
    mime_type: Mapped[str | None] = mapped_column(String(200), nullable=True)
    output_contract_key: Mapped[str | None] = mapped_column(String(200), nullable=True)
    output_contract_version: Mapped[int | None] = mapped_column(Integer, nullable=True)
    production_job_id: Mapped[UUID | None] = mapped_column(
        PGUUID(as_uuid=True),
        ForeignKey("production_jobs.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    resolved_context: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    artifact_metadata: Mapped[dict[str, Any] | None] = mapped_column("metadata", JSONB, nullable=True)
    review_status: Mapped[str | None] = mapped_column(String(30), nullable=True)
    review_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now())


class PublicationModel(Base):
    __tablename__ = "publications"
    # Parity with migration 0010. NULL post_id rows are not constrained (SQL NULL semantics), same as the DB.
    __table_args__ = (UniqueConstraint("post_id", "platform", "destination", name="uq_publications_post_platform_destination"),)

    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    knowledge_unit_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), ForeignKey("knowledge_units.id", ondelete="RESTRICT"), nullable=False)
    post_id: Mapped[UUID | None] = mapped_column(PGUUID(as_uuid=True), ForeignKey("posts.id", ondelete="SET NULL"), nullable=True)
    artifact_id: Mapped[UUID | None] = mapped_column(PGUUID(as_uuid=True), ForeignKey("artifacts.id", ondelete="RESTRICT"), nullable=True, index=True)
    connection_id: Mapped[UUID | None] = mapped_column(PGUUID(as_uuid=True),ForeignKey("managed_connections.id"),nullable=True)
    platform: Mapped[str] = mapped_column(String(50), nullable=False, default="telegram")
    destination: Mapped[str] = mapped_column(String(500), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(50), nullable=False, default="DRAFT")
    external_id: Mapped[str | None] = mapped_column(String(500), nullable=True)
    external_ids: Mapped[list | None] = mapped_column(JSONB, nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    knowledge_unit: Mapped[KnowledgeUnitModel] = relationship(back_populates="publications")
    post: Mapped[PostModel | None] = relationship(back_populates="publications")


class ScheduleModel(Base):
    __tablename__ = "schedules"

    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    name: Mapped[str] = mapped_column(String(300), nullable=False)
    status: Mapped[str] = mapped_column(String(30), nullable=False, default="DRAFT")
    timezone: Mapped[str] = mapped_column(String(100), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now())
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    idempotency_key: Mapped[str | None] = mapped_column(String(100), nullable=True, unique=True)
    telegram_review: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    items: Mapped[list["ScheduleItemModel"]] = relationship(back_populates="schedule", cascade="all, delete-orphan")


class ScheduleItemModel(Base):
    __tablename__ = "schedule_items"
    __table_args__ = (
        UniqueConstraint("schedule_id", "position", name="uq_schedule_items_schedule_position"),
        UniqueConstraint("schedule_id", "post_id", name="uq_schedule_items_schedule_post"),
        UniqueConstraint("schedule_id", "artifact_id", name="uq_schedule_items_schedule_artifact"),
        CheckConstraint(
            "((post_id IS NOT NULL AND artifact_id IS NULL) OR "
            "(post_id IS NULL AND artifact_id IS NOT NULL))",
            name="ck_schedule_items_single_content_reference",
        ),
    )

    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    schedule_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), ForeignKey("schedules.id", ondelete="CASCADE"), nullable=False)
    post_id: Mapped[UUID | None] = mapped_column(PGUUID(as_uuid=True), ForeignKey("posts.id", ondelete="RESTRICT"), nullable=True)
    artifact_id: Mapped[UUID | None] = mapped_column(PGUUID(as_uuid=True), ForeignKey("artifacts.id", ondelete="RESTRICT"), nullable=True)
    position: Mapped[int] = mapped_column(Integer, nullable=False)
    scheduled_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    status: Mapped[str] = mapped_column(String(30), nullable=False, default="PENDING")
    publication_id: Mapped[UUID | None] = mapped_column(PGUUID(as_uuid=True), ForeignKey("publications.id", ondelete="SET NULL"), nullable=True)
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now())
    processing_started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    schedule: Mapped["ScheduleModel"] = relationship(back_populates="items")
    post: Mapped[PostModel | None] = relationship()
    artifact: Mapped[ArtifactModel | None] = relationship()
    publication: Mapped["PublicationModel | None"] = relationship()


class BookMapSectionModel(Base):
    __tablename__ = "book_map_sections"
    __table_args__ = (UniqueConstraint("source_id", "section_index", name="uq_book_map_sections_source_index"),)

    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    source_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), ForeignKey("sources.id", ondelete="CASCADE"), nullable=False)
    section_index: Mapped[int] = mapped_column(Integer, nullable=False)
    page_start: Mapped[int] = mapped_column(Integer, nullable=False)
    page_end: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(30), nullable=False, default="PENDING")
    payload: Mapped[str | None] = mapped_column(Text, nullable=True)
    error_code: Mapped[str | None] = mapped_column(String(80), nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now())
    source: Mapped[SourceModel] = relationship(back_populates="book_map_sections")


class DiscoveryChunkModel(Base):
    __tablename__ = "discovery_chunks"
    __table_args__ = (UniqueConstraint("topic_id", "chunk_index", name="uq_discovery_chunks_topic_index"),)

    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    topic_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), ForeignKey("topics.id", ondelete="CASCADE"), nullable=False)
    chunk_index: Mapped[int] = mapped_column(Integer, nullable=False)
    page_start: Mapped[int] = mapped_column(Integer, nullable=False)
    page_end: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(30), nullable=False, default="PENDING")
    error_code: Mapped[str | None] = mapped_column(String(80), nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    topic: Mapped[TopicModel] = relationship(back_populates="chunks")


class DiscoveryJobModel(Base):
    __tablename__ = "discovery_jobs"
    __table_args__ = (
        # Parity with migration 0006: one active (QUEUED/RUNNING) discovery job per source.
        Index("uq_discovery_jobs_active_source", "source_id", unique=True,
              postgresql_where=text("status IN ('QUEUED', 'RUNNING')"), sqlite_where=text("status IN ('QUEUED', 'RUNNING')")),
    )

    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    source_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), ForeignKey("sources.id", ondelete="CASCADE"), nullable=False)
    status: Mapped[str] = mapped_column(String(30), nullable=False)
    stage: Mapped[str] = mapped_column(String(50), nullable=False)
    topics_total: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    topics_completed: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    chunks_total: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    chunks_completed: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    materials_discovered: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    current_topic_id: Mapped[UUID | None] = mapped_column(PGUUID(as_uuid=True), ForeignKey("topics.id", ondelete="SET NULL"), nullable=True)
    current_chunk_id: Mapped[UUID | None] = mapped_column(PGUUID(as_uuid=True), ForeignKey("discovery_chunks.id", ondelete="SET NULL"), nullable=True)
    error_code: Mapped[str | None] = mapped_column(String(80), nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    retryable: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    resolved_prompts: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now())
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    source: Mapped[SourceModel] = relationship(back_populates="discovery_jobs")
class PromptTemplateModel(Base):
    __tablename__ = "prompt_templates"
    __table_args__ = (UniqueConstraint("key", name="uq_prompt_templates_key"),)
    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    key: Mapped[str] = mapped_column(String(200), nullable=False)
    name: Mapped[str] = mapped_column(String(300), nullable=False)
    purpose: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now())
    versions: Mapped[list["PromptTemplateVersionModel"]] = relationship(back_populates="template", cascade="all, delete-orphan", order_by="PromptTemplateVersionModel.version")


class PromptTemplateVersionModel(Base):
    __tablename__ = "prompt_template_versions"
    __table_args__ = (
        UniqueConstraint("prompt_template_id", "version", name="uq_prompt_template_versions_template_version"),
        # Parity with migration 0015: at most one PUBLISHED version per template (partial unique index).
        Index("uq_prompt_template_versions_active", "prompt_template_id", unique=True,
              postgresql_where=text("status = 'PUBLISHED'"), sqlite_where=text("status = 'PUBLISHED'")),
    )
    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    prompt_template_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), ForeignKey("prompt_templates.id", ondelete="CASCADE"), nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    body: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(30), nullable=False, default="DRAFT")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now())
    template: Mapped[PromptTemplateModel] = relationship(back_populates="versions")

class ProductionRecipeModel(Base):
    __tablename__ = "production_recipes"
    __table_args__ = (UniqueConstraint("key", name="uq_production_recipes_key"),)

    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    key: Mapped[str] = mapped_column(String(200), nullable=False)
    name: Mapped[str] = mapped_column(String(300), nullable=False)
    purpose: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now())


class ProductionRecipeVersionModel(Base):
    __tablename__ = "production_recipe_versions"
    __table_args__ = (
        UniqueConstraint("recipe_id", "version", name="uq_production_recipe_versions_recipe_version"),
        CheckConstraint("version > 0", name="ck_production_recipe_versions_positive_version"),
        CheckConstraint("status IN ('DRAFT', 'PUBLISHED', 'ARCHIVED')", name="ck_production_recipe_versions_status"),
        Index(
            "uq_production_recipe_versions_published",
            "recipe_id",
            unique=True,
            postgresql_where=text("status = 'PUBLISHED'"),
        ),
    )

    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    recipe_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), ForeignKey("production_recipes.id", ondelete="CASCADE"), nullable=False, index=True)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    definition: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    status: Mapped[str] = mapped_column(String(30), nullable=False, default="DRAFT")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now())


class EditorialIdentityModel(Base):
    __tablename__ = "editorial_identities"
    __table_args__ = (UniqueConstraint("key", name="uq_editorial_identities_key"),)

    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    key: Mapped[str] = mapped_column(String(200), nullable=False)
    name: Mapped[str] = mapped_column(String(300), nullable=False)
    purpose: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now())


class EditorialIdentityVersionModel(Base):
    __tablename__ = "editorial_identity_versions"
    __table_args__ = (
        UniqueConstraint("identity_id", "version", name="uq_editorial_identity_versions_identity_version"),
        CheckConstraint("version > 0", name="ck_editorial_identity_versions_positive_version"),
        CheckConstraint("status IN ('DRAFT', 'PUBLISHED', 'ARCHIVED')", name="ck_editorial_identity_versions_status"),
        Index(
            "uq_editorial_identity_versions_published",
            "identity_id",
            unique=True,
            postgresql_where=text("status = 'PUBLISHED'"),
        ),
    )

    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    identity_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), ForeignKey("editorial_identities.id", ondelete="CASCADE"), nullable=False, index=True)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    definition: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    status: Mapped[str] = mapped_column(String(30), nullable=False, default="DRAFT")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now())


class ProductionPolicyModel(Base):
    __tablename__ = "production_policies"
    __table_args__ = (UniqueConstraint("key", name="uq_production_policies_key"),)

    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    key: Mapped[str] = mapped_column(String(200), nullable=False)
    name: Mapped[str] = mapped_column(String(300), nullable=False)
    purpose: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now())


class ProductionPolicyVersionModel(Base):
    __tablename__ = "production_policy_versions"
    __table_args__ = (
        UniqueConstraint("policy_id", "version", name="uq_production_policy_versions_policy_version"),
        CheckConstraint("version > 0", name="ck_production_policy_versions_positive_version"),
        CheckConstraint("status IN ('DRAFT', 'PUBLISHED', 'ARCHIVED')", name="ck_production_policy_versions_status"),
        Index("uq_production_policy_versions_published", "policy_id", unique=True, postgresql_where=text("status = 'PUBLISHED'")),
    )

    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    policy_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), ForeignKey("production_policies.id", ondelete="CASCADE"), nullable=False, index=True)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    definition: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    status: Mapped[str] = mapped_column(String(30), nullable=False, default="DRAFT")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now())


class ProductionProductModel(Base):
    __tablename__ = "production_products"
    __table_args__ = (
        UniqueConstraint("key", name="uq_production_products_key"),
        CheckConstraint(
            "(parent_product_id IS NULL AND derived_from_version_id IS NULL) OR "
            "(parent_product_id IS NOT NULL AND derived_from_version_id IS NOT NULL)",
            name="ck_production_products_derivation_refs_pair",
        ),
        ForeignKeyConstraint(
            ["derived_from_version_id", "parent_product_id"],
            ["production_product_versions.id", "production_product_versions.product_id"],
            name="fk_production_products_source_version_matches_parent",
            ondelete="RESTRICT",
        ),
    )

    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    key: Mapped[str] = mapped_column(String(200), nullable=False)
    name: Mapped[str] = mapped_column(String(300), nullable=False)
    purpose: Mapped[str] = mapped_column(Text, nullable=False)
    parent_product_id: Mapped[UUID | None] = mapped_column(
        PGUUID(as_uuid=True), ForeignKey("production_products.id", ondelete="RESTRICT"), nullable=True, index=True
    )
    derived_from_version_id: Mapped[UUID | None] = mapped_column(
        PGUUID(as_uuid=True), nullable=True, index=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now())


class ProductionProductVersionModel(Base):
    __tablename__ = "production_product_versions"
    __table_args__ = (
        UniqueConstraint("product_id", "version", name="uq_production_product_versions_product_version"),
        UniqueConstraint("id", "product_id", name="uq_production_product_versions_id_product"),
        CheckConstraint("version > 0", name="ck_production_product_versions_positive_version"),
        CheckConstraint("status IN ('DRAFT', 'PUBLISHED', 'ARCHIVED')", name="ck_production_product_versions_status"),
        Index("uq_production_product_versions_published", "product_id", unique=True, postgresql_where=text("status = 'PUBLISHED'")),
    )

    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    product_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), ForeignKey("production_products.id", ondelete="CASCADE"), nullable=False, index=True)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    definition: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    status: Mapped[str] = mapped_column(String(30), nullable=False, default="DRAFT")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now())


class OutputContractModel(Base):
    __tablename__ = "output_contracts"
    __table_args__ = (UniqueConstraint("key", name="uq_output_contracts_key"),)

    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    key: Mapped[str] = mapped_column(String(200), nullable=False)
    name: Mapped[str] = mapped_column(String(300), nullable=False)
    purpose: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now())


class OutputContractVersionModel(Base):
    __tablename__ = "output_contract_versions"
    __table_args__ = (
        UniqueConstraint("contract_id", "version", name="uq_output_contract_versions_contract_version"),
        CheckConstraint("version > 0", name="ck_output_contract_versions_positive_version"),
        CheckConstraint("status IN ('DRAFT', 'PUBLISHED', 'ARCHIVED')", name="ck_output_contract_versions_status"),
        Index(
            "uq_output_contract_versions_published",
            "contract_id",
            unique=True,
            postgresql_where=text("status = 'PUBLISHED'"),
        ),
    )

    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    contract_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), ForeignKey("output_contracts.id", ondelete="CASCADE"), nullable=False, index=True)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    definition: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    status: Mapped[str] = mapped_column(String(30), nullable=False, default="DRAFT")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now())


class LiveLocationOperationModel(Base):
    __tablename__ = 'live_location_operations'
    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    publication_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), ForeignKey('publications.id'), nullable=False, index=True)
    action: Mapped[str] = mapped_column(String(20), nullable=False)
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default='DRAFT')
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class DistributionSelectionModel(Base):
    """Distribution intent is not content metadata or execution permission."""
    __tablename__ = 'distribution_selections'
    artifact_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), ForeignKey('artifacts.id', ondelete='CASCADE'), primary_key=True)
    platforms: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    source_fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    saved_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())


class PlatformCopyModel(Base):
    __tablename__ = 'platform_copies'
    artifact_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), ForeignKey('artifacts.id',ondelete='CASCADE'),primary_key=True)
    platform: Mapped[str] = mapped_column(String(30),primary_key=True)
    source_fingerprint: Mapped[str] = mapped_column(String(64),nullable=False)
    selected_media_id: Mapped[UUID | None]=mapped_column(PGUUID(as_uuid=True),ForeignKey('platform_copy_media.id'),nullable=True)
    fields: Mapped[dict] = mapped_column(JSONB,nullable=False)
    origin: Mapped[str] = mapped_column(String(30),nullable=False)
    version: Mapped[int] = mapped_column(Integer,nullable=False,default=1)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True),nullable=False,server_default=func.now())


class PlatformCopyMediaModel(Base):
    """Immutable private derivative, separate from the original bank inventory."""
    __tablename__='platform_copy_media'
    id: Mapped[UUID]=mapped_column(PGUUID(as_uuid=True),primary_key=True,default=uuid4)
    artifact_id: Mapped[UUID]=mapped_column(PGUUID(as_uuid=True),ForeignKey('artifacts.id',ondelete='CASCADE'),nullable=False)
    platform: Mapped[str]=mapped_column(String(30),nullable=False)
    source_fingerprint: Mapped[str]=mapped_column(String(64),nullable=False)
    source_sha256: Mapped[str]=mapped_column(String(64),nullable=False)
    sha256: Mapped[str]=mapped_column(String(64),nullable=False)
    storage_uri: Mapped[str]=mapped_column(Text,nullable=False)
    mime_type: Mapped[str]=mapped_column(String(100),nullable=False)
    recipe: Mapped[dict]=mapped_column(JSONB,nullable=False)
    measurements: Mapped[dict]=mapped_column(JSONB,nullable=False)
    created_at: Mapped[datetime]=mapped_column(DateTime(timezone=True),server_default=func.now(),nullable=False)


class PlatformMediaInspectionModel(Base):
    __tablename__='platform_media_inspections'
    id: Mapped[UUID]=mapped_column(PGUUID(as_uuid=True),primary_key=True,default=uuid4)
    artifact_id: Mapped[UUID]=mapped_column(PGUUID(as_uuid=True),ForeignKey('artifacts.id',ondelete='CASCADE'),nullable=False)
    platform: Mapped[str]=mapped_column(String(30),nullable=False)
    source_fingerprint: Mapped[str]=mapped_column(String(64),nullable=False)
    copy_version: Mapped[int]=mapped_column(Integer,nullable=False)
    media_id: Mapped[UUID | None]=mapped_column(PGUUID(as_uuid=True),ForeignKey('platform_copy_media.id'),nullable=True)
    selected: Mapped[bool]=mapped_column(Boolean,nullable=False)
    sha256: Mapped[str]=mapped_column(String(64),nullable=False)
    probe_version: Mapped[str]=mapped_column(String(30),nullable=False)
    result: Mapped[dict]=mapped_column(JSONB,nullable=False)
    created_at: Mapped[datetime]=mapped_column(DateTime(timezone=True),server_default=func.now(),nullable=False)


class InstagramOAuthFlowModel(Base):
    __tablename__='instagram_oauth_flows'
    client_business_id:Mapped[str|None]=mapped_column(String(100),nullable=True)
    id: Mapped[str]=mapped_column(String(64),primary_key=True)
    session_hash: Mapped[str]=mapped_column(String(64),nullable=False)
    browser_hash: Mapped[str]=mapped_column(String(64),nullable=False)
    config_hash: Mapped[str]=mapped_column(String(64),nullable=False)
    expires_at: Mapped[datetime]=mapped_column(DateTime(timezone=True),nullable=False)
    consumed: Mapped[bool]=mapped_column(Boolean,nullable=False,default=False)
    token_ciphertext: Mapped[str | None]=mapped_column(Text,nullable=True)
    accounts: Mapped[list]=mapped_column(JSONB,nullable=False,default=list)
    scopes: Mapped[list]=mapped_column(JSONB,nullable=False,default=list)
    token_expires_at: Mapped[datetime | None]=mapped_column(DateTime(timezone=True),nullable=True)


class InstagramConnectionModel(Base):
    __tablename__='instagram_connections'
    client_business_id:Mapped[str|None]=mapped_column(String(100),nullable=True)
    token_type:Mapped[str|None]=mapped_column(String(60),nullable=True)
    enabled:Mapped[bool]=mapped_column(Boolean,nullable=False,default=True,server_default='true')
    last_check_at:Mapped[datetime|None]=mapped_column(DateTime(timezone=True),nullable=True)
    last_check_ok:Mapped[bool|None]=mapped_column(Boolean,nullable=True)
    last_check_error:Mapped[str|None]=mapped_column(String(100),nullable=True)
    id: Mapped[int]=mapped_column(Integer,primary_key=True)
    account_id: Mapped[str]=mapped_column(String(100),nullable=False)
    username: Mapped[str]=mapped_column(String(100),nullable=False)
    token_ciphertext: Mapped[str]=mapped_column(Text,nullable=False)
    scopes: Mapped[list]=mapped_column(JSONB,nullable=False)
    config_hash: Mapped[str]=mapped_column(String(64),nullable=False)
    token_expires_at: Mapped[datetime | None]=mapped_column(DateTime(timezone=True),nullable=True)
    connected_at: Mapped[datetime]=mapped_column(DateTime(timezone=True),nullable=False)


class ManagedConnectionModel(Base):
    __tablename__='managed_connections'
    enabled: Mapped[bool]=mapped_column(Boolean,nullable=False,default=True,server_default='true')
    last_check_ok: Mapped[bool]=mapped_column(Boolean,nullable=False,default=True,server_default='true')
    last_check_at: Mapped[datetime | None]=mapped_column(DateTime(timezone=True),nullable=True)
    id: Mapped[UUID]=mapped_column(PGUUID(as_uuid=True),primary_key=True,default=uuid4)
    platform: Mapped[str]=mapped_column(String(30),nullable=False)
    label: Mapped[str]=mapped_column(String(100),nullable=False)
    secret_ciphertext: Mapped[str]=mapped_column(Text,nullable=False)
    details: Mapped[dict]=mapped_column(JSONB,nullable=False)
    verified_at: Mapped[datetime]=mapped_column(DateTime(timezone=True),nullable=False)


class PlatformAppSettingsModel(Base):
    __tablename__='platform_app_settings'
    platform: Mapped[str]=mapped_column(String(30),primary_key=True)
    ciphertext: Mapped[str]=mapped_column(Text,nullable=False)

class LegacyTelegramBindingModel(Base):
    __tablename__='legacy_telegram_binding'
    id: Mapped[int]=mapped_column(Integer,primary_key=True)
    connection_id: Mapped[UUID]=mapped_column(PGUUID(as_uuid=True),ForeignKey('managed_connections.id'),nullable=False)
    original_destination: Mapped[str]=mapped_column(String(500),nullable=False)

class ArtifactOrganizationModel(Base):
    __tablename__='artifact_organization'
    artifact_id: Mapped[UUID]=mapped_column(PGUUID(as_uuid=True),ForeignKey('artifacts.id',ondelete='CASCADE'),primary_key=True)
    title: Mapped[str]=mapped_column(String(500),nullable=False,default='')
    series: Mapped[str]=mapped_column(String(200),nullable=False,default='')
    category: Mapped[str]=mapped_column(String(200),nullable=False,default='')
    version: Mapped[int]=mapped_column(Integer,nullable=False,default=1)
    updated_at: Mapped[datetime]=mapped_column(DateTime(timezone=True),nullable=False)


class CopySuggestionModel(Base):
    """Draft proposals, never execution permission or original approval."""
    __tablename__='copy_suggestions'
    id:Mapped[UUID]=mapped_column(PGUUID(as_uuid=True),primary_key=True,default=uuid4)
    artifact_id:Mapped[UUID]=mapped_column(PGUUID(as_uuid=True),ForeignKey('artifacts.id',ondelete='CASCADE'),nullable=False)
    platform:Mapped[str]=mapped_column(String(30),nullable=False)
    source_fingerprint:Mapped[str]=mapped_column(String(64),nullable=False)
    copy_version:Mapped[int]=mapped_column(Integer,nullable=False)
    fields_digest:Mapped[str]=mapped_column(String(64),nullable=False)
    fields:Mapped[dict]=mapped_column(JSONB,nullable=False)
    prompt_version:Mapped[str]=mapped_column(String(100),nullable=False)
    state:Mapped[str]=mapped_column(String(30),nullable=False)
    created_at:Mapped[datetime]=mapped_column(DateTime(timezone=True),nullable=False,server_default=func.now())
    applied_at:Mapped[datetime|None]=mapped_column(DateTime(timezone=True),nullable=True)


class InstagramExecutionModel(Base):
    """Pinned provider attempt. No secret or media grant URL is stored here."""
    __tablename__='instagram_executions'
    connection_binding:Mapped[dict]=mapped_column(JSONB,nullable=False,default=dict,server_default='{}')
    id:Mapped[UUID]=mapped_column(PGUUID(as_uuid=True),primary_key=True,default=uuid4)
    artifact_id:Mapped[UUID]=mapped_column(PGUUID(as_uuid=True),ForeignKey('artifacts.id'),nullable=False)
    inspection_id:Mapped[UUID|None]=mapped_column(PGUUID(as_uuid=True),ForeignKey('platform_media_inspections.id'),nullable=True)
    account_id:Mapped[str]=mapped_column(String(100),nullable=False)
    source_fingerprint:Mapped[str]=mapped_column(String(64),nullable=False)
    copy_version:Mapped[int]=mapped_column(Integer,nullable=False)
    media_sha256:Mapped[str]=mapped_column(String(64),nullable=False)
    kind:Mapped[str]=mapped_column(String(10),nullable=False)
    caption:Mapped[str]=mapped_column(Text,nullable=False)
    alt_text:Mapped[str]=mapped_column(Text,nullable=False)
    share_to_feed:Mapped[bool|None]=mapped_column(Boolean,nullable=True)
    state:Mapped[str]=mapped_column(String(40),nullable=False)
    container_id:Mapped[str|None]=mapped_column(String(100),nullable=True)
    media_id:Mapped[str|None]=mapped_column(String(100),nullable=True)
    error_code:Mapped[str|None]=mapped_column(String(100),nullable=True)
    permalink:Mapped[str|None]=mapped_column(Text,nullable=True)
    created_at:Mapped[datetime]=mapped_column(DateTime(timezone=True),nullable=False,server_default=func.now())
    updated_at:Mapped[datetime]=mapped_column(DateTime(timezone=True),nullable=False,server_default=func.now())


class InstagramPlanDraftModel(Base):
    """Private review snapshot, deliberately separate from runnable schedules."""
    __tablename__='instagram_plan_drafts'
    id:Mapped[UUID]=mapped_column(PGUUID(as_uuid=True),primary_key=True,default=uuid4)
    artifact_id:Mapped[UUID]=mapped_column(PGUUID(as_uuid=True),ForeignKey('artifacts.id'),nullable=False)
    snapshot_hash:Mapped[str]=mapped_column(String(64),nullable=False)
    snapshot:Mapped[dict]=mapped_column(JSONB,nullable=False)
    state:Mapped[str]=mapped_column(String(20),nullable=False)
    created_at:Mapped[datetime]=mapped_column(DateTime(timezone=True),nullable=False,server_default=func.now())


class YouTubeUploadModel(Base):
    """Pinned dormant upload. Session capability encrypted, never in API payloads."""
    __tablename__='youtube_uploads'
    id:Mapped[UUID]=mapped_column(PGUUID(as_uuid=True),primary_key=True,default=uuid4)
    artifact_id:Mapped[UUID]=mapped_column(PGUUID(as_uuid=True),ForeignKey('artifacts.id'),nullable=False)
    channel_id:Mapped[str]=mapped_column(String(100),nullable=False)
    source_fingerprint:Mapped[str]=mapped_column(String(64),nullable=False)
    copy_version:Mapped[int]=mapped_column(Integer,nullable=False)
    media_sha256:Mapped[str]=mapped_column(String(64),nullable=False)
    total_bytes:Mapped[int]=mapped_column(BigInteger,nullable=False)
    metadata_snapshot:Mapped[dict]=mapped_column(JSONB,nullable=False)
    state:Mapped[str]=mapped_column(String(40),nullable=False)
    session_ciphertext:Mapped[str|None]=mapped_column(Text,nullable=True)
    received_bytes:Mapped[int]=mapped_column(BigInteger,nullable=False,default=0)
    retry_not_before:Mapped[datetime|None]=mapped_column(DateTime(timezone=True),nullable=True)
    video_id:Mapped[str|None]=mapped_column(String(20),nullable=True)
    error_code:Mapped[str|None]=mapped_column(String(100),nullable=True)
    created_at:Mapped[datetime]=mapped_column(DateTime(timezone=True),nullable=False,server_default=func.now())
    updated_at:Mapped[datetime]=mapped_column(DateTime(timezone=True),nullable=False,server_default=func.now())


class YouTubeReviewDraftModel(Base):
    """Private preparation, distinct from upload jobs and publishing consent."""
    __tablename__='youtube_review_drafts'
    id:Mapped[UUID]=mapped_column(PGUUID(as_uuid=True),primary_key=True,default=uuid4)
    artifact_id:Mapped[UUID]=mapped_column(PGUUID(as_uuid=True),ForeignKey('artifacts.id'),nullable=False,index=True)
    snapshot_hash:Mapped[str]=mapped_column(String(64),nullable=False)
    snapshot:Mapped[dict]=mapped_column(JSONB,nullable=False)
    state:Mapped[str]=mapped_column(String(20),nullable=False)
    created_at:Mapped[datetime]=mapped_column(DateTime(timezone=True),nullable=False,server_default=func.now())


class FacebookExecutionModel(Base):
    """Dormant pinned Page text/photo attempt, not a publishing grant."""
    __tablename__='facebook_executions'
    id:Mapped[UUID]=mapped_column(PGUUID(as_uuid=True),primary_key=True,default=uuid4)
    artifact_id:Mapped[UUID]=mapped_column(PGUUID(as_uuid=True),ForeignKey('artifacts.id'),nullable=False)
    page_id:Mapped[str]=mapped_column(String(100),nullable=False)
    source_fingerprint:Mapped[str]=mapped_column(String(64),nullable=False)
    copy_version:Mapped[int]=mapped_column(Integer,nullable=False)
    kind:Mapped[str]=mapped_column(String(10),nullable=False)
    message:Mapped[str]=mapped_column(Text,nullable=False)
    mime_type:Mapped[str|None]=mapped_column(String(100),nullable=True)
    media_sha256:Mapped[str|None]=mapped_column(String(64),nullable=True)
    total_bytes:Mapped[int]=mapped_column(BigInteger,nullable=False)
    runtime_snapshot:Mapped[dict|None]=mapped_column(JSONB,nullable=True)
    runtime_hash:Mapped[str|None]=mapped_column(String(64),nullable=True)
    evidence_ref:Mapped[str|None]=mapped_column(Text,nullable=True)
    due_at:Mapped[datetime|None]=mapped_column(DateTime(timezone=True),nullable=True)
    approved_until:Mapped[datetime|None]=mapped_column(DateTime(timezone=True),nullable=True)
    state:Mapped[str]=mapped_column(String(40),nullable=False)
    post_id:Mapped[str|None]=mapped_column(String(201),nullable=True)
    photo_id:Mapped[str|None]=mapped_column(String(100),nullable=True)
    permalink:Mapped[str|None]=mapped_column(Text,nullable=True)
    error_code:Mapped[str|None]=mapped_column(String(100),nullable=True)
    created_at:Mapped[datetime]=mapped_column(DateTime(timezone=True),nullable=False,server_default=func.now())
    updated_at:Mapped[datetime]=mapped_column(DateTime(timezone=True),nullable=False,server_default=func.now())


class FacebookReviewDraftModel(Base):
    """Private preparation, distinct from upload jobs and publishing consent."""
    __tablename__='facebook_review_drafts'
    id:Mapped[UUID]=mapped_column(PGUUID(as_uuid=True),primary_key=True,default=uuid4)
    artifact_id:Mapped[UUID]=mapped_column(PGUUID(as_uuid=True),ForeignKey('artifacts.id'),nullable=False,index=True)
    snapshot_hash:Mapped[str]=mapped_column(String(64),nullable=False)
    snapshot:Mapped[dict]=mapped_column(JSONB,nullable=False)
    state:Mapped[str]=mapped_column(String(20),nullable=False)
    created_at:Mapped[datetime]=mapped_column(DateTime(timezone=True),nullable=False,server_default=func.now())


class InstagramPageConnectionModel(Base):
    __tablename__='instagram_page_connections'
    id:Mapped[int]=mapped_column(Integer,primary_key=True)
    account_id:Mapped[str]=mapped_column(String(100),nullable=False)
    username:Mapped[str]=mapped_column(String(100),nullable=False)
    page_id:Mapped[str]=mapped_column(String(100),nullable=False)
    page_name:Mapped[str]=mapped_column(String(500),nullable=False)
    token_ciphertext:Mapped[str]=mapped_column(Text,nullable=False)
    config_hash:Mapped[str]=mapped_column(String(64),nullable=False)
    token_expires_at:Mapped[datetime|None]=mapped_column(DateTime(timezone=True),nullable=True)
    connected_at:Mapped[datetime]=mapped_column(DateTime(timezone=True),nullable=False)
    last_check_at:Mapped[datetime|None]=mapped_column(DateTime(timezone=True),nullable=True)
    last_check_ok:Mapped[bool|None]=mapped_column(Boolean,nullable=True)
    enabled:Mapped[bool]=mapped_column(Boolean,nullable=False,default=True)


class InstagramPageOAuthFlowModel(Base):
    __tablename__='instagram_page_oauth_flows'
    id:Mapped[str]=mapped_column(String(64),primary_key=True)
    session_hash:Mapped[str]=mapped_column(String(64),nullable=False)
    browser_hash:Mapped[str]=mapped_column(String(64),nullable=False)
    config_hash:Mapped[str]=mapped_column(String(64),nullable=False)
    expires_at:Mapped[datetime]=mapped_column(DateTime(timezone=True),nullable=False)
    consumed:Mapped[bool]=mapped_column(Boolean,nullable=False,default=False)
    token_ciphertext:Mapped[str|None]=mapped_column(Text,nullable=True)
    accounts:Mapped[list]=mapped_column(JSONB,nullable=False,default=list)


class InstagramDirectConnectionModel(Base):
    __tablename__='instagram_direct_connections'
    id:Mapped[int]=mapped_column(Integer,primary_key=True)
    account_id:Mapped[str]=mapped_column(String(100),nullable=False)
    username:Mapped[str]=mapped_column(String(100),nullable=False)
    token_ciphertext:Mapped[str]=mapped_column(Text,nullable=False)
    config_hash:Mapped[str]=mapped_column(String(64),nullable=False)
    scopes:Mapped[list]=mapped_column(JSONB,nullable=False)
    token_expires_at:Mapped[datetime]=mapped_column(DateTime(timezone=True),nullable=False)
    connected_at:Mapped[datetime]=mapped_column(DateTime(timezone=True),nullable=False)
    last_check_at:Mapped[datetime|None]=mapped_column(DateTime(timezone=True),nullable=True)
    last_check_ok:Mapped[bool|None]=mapped_column(Boolean,nullable=True)
    enabled:Mapped[bool]=mapped_column(Boolean,nullable=False,default=True)


class InstagramDirectOAuthFlowModel(Base):
    __tablename__='instagram_direct_oauth_flows'
    id:Mapped[str]=mapped_column(String(64),primary_key=True)
    session_hash:Mapped[str]=mapped_column(String(64),nullable=False)
    browser_hash:Mapped[str]=mapped_column(String(64),nullable=False)
    config_hash:Mapped[str]=mapped_column(String(64),nullable=False)
    expires_at:Mapped[datetime]=mapped_column(DateTime(timezone=True),nullable=False)
    consumed:Mapped[bool]=mapped_column(Boolean,nullable=False,default=False)
    token_ciphertext:Mapped[str|None]=mapped_column(Text,nullable=True)
    accounts:Mapped[list]=mapped_column(JSONB,nullable=False,default=list)


class InstagramPublishDecisionModel(Base):
    """Exact owner decision. A draft or central approval is never this record."""
    __tablename__='instagram_publish_decisions'
    id:Mapped[UUID]=mapped_column(PGUUID(as_uuid=True),primary_key=True,default=uuid4)
    execution_id:Mapped[UUID]=mapped_column(PGUUID(as_uuid=True),ForeignKey('instagram_executions.id'),nullable=False,index=True)
    snapshot_hash:Mapped[str]=mapped_column(String(64),nullable=False)
    snapshot:Mapped[dict]=mapped_column(JSONB,nullable=False)
    evidence_ref:Mapped[str]=mapped_column(Text,nullable=False)
    state:Mapped[str]=mapped_column(String(20),nullable=False)
    created_at:Mapped[datetime]=mapped_column(DateTime(timezone=True),nullable=False)
    expires_at:Mapped[datetime]=mapped_column(DateTime(timezone=True),nullable=False)


class InstagramMediaGrantModel(Base):
    """Revocable capability digest only. No public URL or secret is saved."""
    __tablename__='instagram_media_grants'
    id:Mapped[UUID]=mapped_column(PGUUID(as_uuid=True),primary_key=True,default=uuid4)
    execution_id:Mapped[UUID]=mapped_column(PGUUID(as_uuid=True),ForeignKey('instagram_executions.id'),nullable=False,index=True)
    decision_id:Mapped[UUID]=mapped_column(PGUUID(as_uuid=True),ForeignKey('instagram_publish_decisions.id'),nullable=False)
    capability_hash:Mapped[str]=mapped_column(String(64),nullable=False,unique=True)
    sha256:Mapped[str]=mapped_column(String(64),nullable=False)
    state:Mapped[str]=mapped_column(String(20),nullable=False)
    reads:Mapped[int]=mapped_column(Integer,nullable=False,default=0)
    created_at:Mapped[datetime]=mapped_column(DateTime(timezone=True),nullable=False)
    expires_at:Mapped[datetime]=mapped_column(DateTime(timezone=True),nullable=False)


class InstagramDispatchModel(Base):
    """Dormant due-time claim. Not registered with the production scheduler."""
    __tablename__='instagram_dispatches'
    id:Mapped[UUID]=mapped_column(PGUUID(as_uuid=True),primary_key=True,default=uuid4)
    execution_id:Mapped[UUID]=mapped_column(PGUUID(as_uuid=True),ForeignKey('instagram_executions.id'),nullable=False,unique=True)
    decision_id:Mapped[UUID]=mapped_column(PGUUID(as_uuid=True),ForeignKey('instagram_publish_decisions.id'),nullable=False)
    due_at:Mapped[datetime]=mapped_column(DateTime(timezone=True),nullable=False)
    state:Mapped[str]=mapped_column(String(30),nullable=False)
    updated_at:Mapped[datetime]=mapped_column(DateTime(timezone=True),nullable=False)


class FacebookPageConnectionModel(Base):
    """Isolated Page connection, never an execution or publishing grant."""
    __tablename__='facebook_page_connections'
    id:Mapped[int]=mapped_column(Integer,primary_key=True)
    page_id:Mapped[str]=mapped_column(String(100),nullable=False)
    page_name:Mapped[str]=mapped_column(String(500),nullable=False)
    token_ciphertext:Mapped[str]=mapped_column(Text,nullable=False)
    config_hash:Mapped[str]=mapped_column(String(64),nullable=False)
    tasks:Mapped[list]=mapped_column(JSONB,nullable=False)
    scopes:Mapped[list]=mapped_column(JSONB,nullable=False)
    token_type:Mapped[str]=mapped_column(String(50),nullable=False)
    token_expires_at:Mapped[datetime|None]=mapped_column(DateTime(timezone=True),nullable=True)
    connected_at:Mapped[datetime]=mapped_column(DateTime(timezone=True),nullable=False)
    last_check_at:Mapped[datetime|None]=mapped_column(DateTime(timezone=True),nullable=True)
    last_check_ok:Mapped[bool|None]=mapped_column(Boolean,nullable=True)
    enabled:Mapped[bool]=mapped_column(Boolean,nullable=False,default=True)


class FacebookPageOAuthFlowModel(Base):
    __tablename__='facebook_page_oauth_flows'
    id:Mapped[str]=mapped_column(String(64),primary_key=True)
    session_hash:Mapped[str]=mapped_column(String(64),nullable=False)
    browser_hash:Mapped[str]=mapped_column(String(64),nullable=False)
    config_hash:Mapped[str]=mapped_column(String(64),nullable=False)
    expires_at:Mapped[datetime]=mapped_column(DateTime(timezone=True),nullable=False)
    consumed:Mapped[bool]=mapped_column(Boolean,nullable=False,default=False)
    token_ciphertext:Mapped[str|None]=mapped_column(Text,nullable=True)
    accounts:Mapped[list]=mapped_column(JSONB,nullable=False,default=list)


class FacebookReelJobModel(Base):
    """Pinned exact Reel decision and write-ahead remote lifecycle, no implicit retry."""
    __tablename__='facebook_reel_jobs'
    id:Mapped[UUID]=mapped_column(PGUUID(as_uuid=True),primary_key=True,default=uuid4)
    artifact_id:Mapped[UUID]=mapped_column(PGUUID(as_uuid=True),ForeignKey('artifacts.id'),nullable=False)
    snapshot:Mapped[dict]=mapped_column(JSONB,nullable=False)
    snapshot_hash:Mapped[str]=mapped_column(String(64),nullable=False)
    state:Mapped[str]=mapped_column(String(40),nullable=False)
    evidence_ref:Mapped[str|None]=mapped_column(Text,nullable=True)
    approved_until:Mapped[datetime|None]=mapped_column(DateTime(timezone=True),nullable=True)
    remote_session:Mapped[dict|None]=mapped_column(JSONB,nullable=True)
    permalink:Mapped[str|None]=mapped_column(Text,nullable=True)
    error_code:Mapped[str|None]=mapped_column(String(100),nullable=True)
    created_at:Mapped[datetime]=mapped_column(DateTime(timezone=True),nullable=False)
    updated_at:Mapped[datetime]=mapped_column(DateTime(timezone=True),nullable=False)

class TikTokConnectionModel(Base):
    """Isolated basic TikTok identity, never an execution grant."""
    __tablename__='tiktok_connections'
    id:Mapped[int]=mapped_column(Integer,primary_key=True)
    open_id:Mapped[str]=mapped_column(String(100),nullable=False)
    display_name:Mapped[str]=mapped_column(String(500),nullable=False)
    token_ciphertext:Mapped[str]=mapped_column(Text,nullable=False)
    config_hash:Mapped[str]=mapped_column(String(64),nullable=False)
    scopes:Mapped[list]=mapped_column(JSONB,nullable=False)
    token_expires_at:Mapped[datetime|None]=mapped_column(DateTime(timezone=True),nullable=True)
    connected_at:Mapped[datetime]=mapped_column(DateTime(timezone=True),nullable=False)
    last_check_at:Mapped[datetime|None]=mapped_column(DateTime(timezone=True),nullable=True)
    last_check_ok:Mapped[bool|None]=mapped_column(Boolean,nullable=True)
    enabled:Mapped[bool]=mapped_column(Boolean,nullable=False,default=True)


class TikTokOAuthFlowModel(Base):
    __tablename__='tiktok_oauth_flows'
    id:Mapped[str]=mapped_column(String(64),primary_key=True)
    session_hash:Mapped[str]=mapped_column(String(64),nullable=False)
    browser_hash:Mapped[str]=mapped_column(String(64),nullable=False)
    config_hash:Mapped[str]=mapped_column(String(64),nullable=False)
    expires_at:Mapped[datetime]=mapped_column(DateTime(timezone=True),nullable=False)
    consumed:Mapped[bool]=mapped_column(Boolean,nullable=False,default=False)
    token_ciphertext:Mapped[str|None]=mapped_column(Text,nullable=True)
    accounts:Mapped[list]=mapped_column(JSONB,nullable=False,default=list)


class YouTubeConnectionModel(Base):
    """Read-only selected YouTube channel, never an execution grant."""
    __tablename__='youtube_connections'
    id:Mapped[int]=mapped_column(Integer,primary_key=True)
    channel_id:Mapped[str]=mapped_column(String(24),nullable=False)
    title:Mapped[str]=mapped_column(String(500),nullable=False)
    token_ciphertext:Mapped[str]=mapped_column(Text,nullable=False)
    config_hash:Mapped[str]=mapped_column(String(64),nullable=False)
    scopes:Mapped[list]=mapped_column(JSONB,nullable=False)
    token_expires_at:Mapped[datetime|None]=mapped_column(DateTime(timezone=True),nullable=True)
    connected_at:Mapped[datetime]=mapped_column(DateTime(timezone=True),nullable=False)
    last_check_at:Mapped[datetime|None]=mapped_column(DateTime(timezone=True),nullable=True)
    last_check_ok:Mapped[bool|None]=mapped_column(Boolean,nullable=True)
    enabled:Mapped[bool]=mapped_column(Boolean,nullable=False,default=True)


class YouTubeOAuthFlowModel(Base):
    __tablename__='youtube_oauth_flows'
    id:Mapped[str]=mapped_column(String(64),primary_key=True)
    session_hash:Mapped[str]=mapped_column(String(64),nullable=False)
    browser_hash:Mapped[str]=mapped_column(String(64),nullable=False)
    config_hash:Mapped[str]=mapped_column(String(64),nullable=False)
    expires_at:Mapped[datetime]=mapped_column(DateTime(timezone=True),nullable=False)
    consumed:Mapped[bool]=mapped_column(Boolean,nullable=False,default=False)
    token_ciphertext:Mapped[str|None]=mapped_column(Text,nullable=True)
    accounts:Mapped[list]=mapped_column(JSONB,nullable=False,default=list)

class TikTokInboxConnectionModel(Base):
    """Sandbox draft consent only, no transfer or execution."""
    __tablename__='tiktok_inbox_connections'
    id:Mapped[int]=mapped_column(Integer,primary_key=True)
    open_id:Mapped[str]=mapped_column(String(100),nullable=False)
    display_name:Mapped[str]=mapped_column(String(500),nullable=False)
    token_ciphertext:Mapped[str]=mapped_column(Text,nullable=False)
    config_hash:Mapped[str]=mapped_column(String(64),nullable=False)
    scopes:Mapped[list]=mapped_column(JSONB,nullable=False)
    token_expires_at:Mapped[datetime|None]=mapped_column(DateTime(timezone=True),nullable=True)
    connected_at:Mapped[datetime]=mapped_column(DateTime(timezone=True),nullable=False)
    last_check_at:Mapped[datetime|None]=mapped_column(DateTime(timezone=True),nullable=True)
    last_check_ok:Mapped[bool|None]=mapped_column(Boolean,nullable=True)
    enabled:Mapped[bool]=mapped_column(Boolean,nullable=False,default=True)


class TikTokInboxOAuthFlowModel(Base):
    __tablename__='tiktok_inbox_oauth_flows'
    id:Mapped[str]=mapped_column(String(64),primary_key=True)
    session_hash:Mapped[str]=mapped_column(String(64),nullable=False)
    browser_hash:Mapped[str]=mapped_column(String(64),nullable=False)
    config_hash:Mapped[str]=mapped_column(String(64),nullable=False)
    expires_at:Mapped[datetime]=mapped_column(DateTime(timezone=True),nullable=False)
    consumed:Mapped[bool]=mapped_column(Boolean,nullable=False,default=False)
    token_ciphertext:Mapped[str|None]=mapped_column(Text,nullable=True)
    accounts:Mapped[list]=mapped_column(JSONB,nullable=False,default=list)


class InstagramBatchDraftModel(Base):
    """Dormant exact batch plan. No HTTP route or scheduler reads it."""
    __tablename__='instagram_batch_drafts'
    __table_args__=(CheckConstraint("state IN ('DRAFT','APPROVED')",name='ck_instagram_batch_draft_state'),)
    id:Mapped[UUID]=mapped_column(PGUUID(as_uuid=True),primary_key=True,default=uuid4)
    request_key:Mapped[str]=mapped_column(String(100),nullable=False,unique=True)
    request_hash:Mapped[str]=mapped_column(String(64),nullable=False)
    snapshot_hash:Mapped[str]=mapped_column(String(64),nullable=False)
    snapshot:Mapped[dict]=mapped_column(JSONB,nullable=False)
    state:Mapped[str]=mapped_column(String(20),nullable=False)
    decision_ids:Mapped[list]=mapped_column(JSONB,nullable=False,default=list)
    evidence_ref:Mapped[str|None]=mapped_column(Text,nullable=True)
    created_at:Mapped[datetime]=mapped_column(DateTime(timezone=True),nullable=False)
    approved_at:Mapped[datetime|None]=mapped_column(DateTime(timezone=True),nullable=True)


class InstagramPrivateBatchReviewModel(Base):
    """Review snapshots only. Never consumed by dispatch or atomic approval."""
    __tablename__='instagram_private_batch_reviews'
    __table_args__=(CheckConstraint("state IN ('DRAFT','CANCELLED')",name='ck_instagram_private_batch_review_state'),)
    id:Mapped[UUID]=mapped_column(PGUUID(as_uuid=True),primary_key=True,default=uuid4)
    request_key:Mapped[str]=mapped_column(String(100),nullable=False,unique=True)
    request_hash:Mapped[str]=mapped_column(String(64),nullable=False)
    snapshot_hash:Mapped[str]=mapped_column(String(64),nullable=False)
    snapshot:Mapped[dict]=mapped_column(JSONB,nullable=False)
    state:Mapped[str]=mapped_column(String(20),nullable=False)
    created_at:Mapped[datetime]=mapped_column(DateTime(timezone=True),nullable=False)


class InstagramPrivateBatchPreparationModel(Base):
    """Dormant private preparation receipt, never a publication decision."""
    __tablename__='instagram_private_batch_preparations'
    id:Mapped[UUID]=mapped_column(PGUUID(as_uuid=True),primary_key=True,default=uuid4)
    review_id:Mapped[UUID]=mapped_column(PGUUID(as_uuid=True),ForeignKey('instagram_private_batch_reviews.id'),nullable=False,unique=True)
    request_key:Mapped[str]=mapped_column(String(100),nullable=False,unique=True)
    snapshot_hash:Mapped[str]=mapped_column(String(64),nullable=False)
    items:Mapped[list]=mapped_column(JSONB,nullable=False)
    created_at:Mapped[datetime]=mapped_column(DateTime(timezone=True),nullable=False)


class InstagramIsolatedControlModel(Base):
    """Unregistered protocol experiment, not consumed by publishing runtime."""
    __tablename__='instagram_isolated_controls'
    dispatch_id:Mapped[UUID]=mapped_column(PGUUID(as_uuid=True),primary_key=True)
    generation:Mapped[int]=mapped_column(Integer,nullable=False)
    version:Mapped[int]=mapped_column(Integer,nullable=False)
    revoked:Mapped[bool]=mapped_column(Boolean,nullable=False)
    pins_hash:Mapped[str]=mapped_column(String(64),nullable=False)
    connection_generation:Mapped[str]=mapped_column(String(64),nullable=False)
    decision_expires_at:Mapped[datetime]=mapped_column(DateTime(timezone=True),nullable=False)
    grant_expires_at:Mapped[datetime]=mapped_column(DateTime(timezone=True),nullable=False)
    grant_active:Mapped[bool]=mapped_column(Boolean,nullable=False)
    reconcile_after:Mapped[datetime|None]=mapped_column(DateTime(timezone=True),nullable=True)


class InstagramIsolatedClaimModel(Base):
    __tablename__='instagram_isolated_claims'
    __table_args__=(UniqueConstraint('dispatch_id','write_step',name='uq_ig_isolated_write_step'),
        CheckConstraint("kind IN ('WRITE','READ')",name='ck_ig_isolated_claim_kind'),
        CheckConstraint("state IN ('ACTIVE','COMPLETED','STOPPED_WITHOUT_WRITE','UNKNOWN','SUPERSEDED')",name='ck_ig_isolated_claim_state'),)
    id:Mapped[UUID]=mapped_column(PGUUID(as_uuid=True),primary_key=True,default=uuid4)
    dispatch_id:Mapped[UUID]=mapped_column(PGUUID(as_uuid=True),ForeignKey('instagram_isolated_controls.dispatch_id'),nullable=False)
    request_key:Mapped[str]=mapped_column(String(100),unique=True,nullable=False)
    request_hash:Mapped[str]=mapped_column(String(64),nullable=False)
    token_hash:Mapped[str]=mapped_column(String(64),unique=True,nullable=False)
    kind:Mapped[str]=mapped_column(String(10),nullable=False)
    write_step:Mapped[str|None]=mapped_column(String(30),nullable=True)
    state:Mapped[str]=mapped_column(String(30),nullable=False)
    generation:Mapped[int]=mapped_column(Integer,nullable=False)
    control_version:Mapped[int]=mapped_column(Integer,nullable=False)
    version:Mapped[int]=mapped_column(Integer,nullable=False)
    worker_id:Mapped[str]=mapped_column(String(100),nullable=False)
    result:Mapped[dict]=mapped_column(JSONB,nullable=False,default=dict)
    created_at:Mapped[datetime]=mapped_column(DateTime(timezone=True),nullable=False)


Index('uq_ig_isolated_active_write',InstagramIsolatedClaimModel.dispatch_id,unique=True,
    postgresql_where=(InstagramIsolatedClaimModel.kind=='WRITE')&(InstagramIsolatedClaimModel.state=='ACTIVE'))
Index('uq_ig_isolated_active_read',InstagramIsolatedClaimModel.dispatch_id,unique=True,
    postgresql_where=(InstagramIsolatedClaimModel.kind=='READ')&(InstagramIsolatedClaimModel.state=='ACTIVE'))


class InstagramIsolatedStopModel(Base):
    __tablename__='instagram_isolated_stops'
    id:Mapped[UUID]=mapped_column(PGUUID(as_uuid=True),primary_key=True,default=uuid4)
    request_key:Mapped[str]=mapped_column(String(100),nullable=False,unique=True)
    scope_hash:Mapped[str]=mapped_column(String(64),nullable=False)
    scope:Mapped[dict]=mapped_column(JSONB,nullable=False)
    created_at:Mapped[datetime]=mapped_column(DateTime(timezone=True),nullable=False)


class InstagramIsolatedStopEventModel(Base):
    __tablename__='instagram_isolated_stop_events'
    __table_args__=(UniqueConstraint('stop_id','dispatch_id','sequence',name='uq_ig_isolated_stop_sequence'),)
    id:Mapped[UUID]=mapped_column(PGUUID(as_uuid=True),primary_key=True,default=uuid4)
    stop_id:Mapped[UUID]=mapped_column(PGUUID(as_uuid=True),ForeignKey('instagram_isolated_stops.id'),nullable=False)
    dispatch_id:Mapped[UUID]=mapped_column(PGUUID(as_uuid=True),ForeignKey('instagram_isolated_controls.dispatch_id'),nullable=False)
    claim_id:Mapped[UUID|None]=mapped_column(PGUUID(as_uuid=True),ForeignKey('instagram_isolated_claims.id'),nullable=True)
    sequence:Mapped[int]=mapped_column(Integer,nullable=False)
    outcome:Mapped[str]=mapped_column(String(40),nullable=False)
    evidence:Mapped[dict]=mapped_column(JSONB,nullable=False)
    created_at:Mapped[datetime]=mapped_column(DateTime(timezone=True),nullable=False)


class InstagramProductionFenceModel(Base):
    """Unregistered exact production linkage, never inferred from synthetic controls."""
    __tablename__='instagram_production_fences'
    dispatch_id:Mapped[UUID]=mapped_column(PGUUID(as_uuid=True),ForeignKey('instagram_dispatches.id'),ForeignKey('instagram_isolated_controls.dispatch_id'),primary_key=True)
    execution_id:Mapped[UUID]=mapped_column(PGUUID(as_uuid=True),ForeignKey('instagram_executions.id'),nullable=False,unique=True)
    decision_id:Mapped[UUID]=mapped_column(PGUUID(as_uuid=True),ForeignKey('instagram_publish_decisions.id'),nullable=False,unique=True)
    grant_id:Mapped[UUID|None]=mapped_column(PGUUID(as_uuid=True),ForeignKey('instagram_media_grants.id'),nullable=True,unique=True)
    created_at:Mapped[datetime]=mapped_column(DateTime(timezone=True),nullable=False)


class InstagramProductionReadModel(Base):
    """Immutable bounded status observation, never authority by itself."""
    __tablename__='instagram_production_reads'
    claim_id:Mapped[UUID]=mapped_column(PGUUID(as_uuid=True),ForeignKey('instagram_isolated_claims.id'),primary_key=True)
    dispatch_id:Mapped[UUID]=mapped_column(PGUUID(as_uuid=True),ForeignKey('instagram_production_fences.dispatch_id'),nullable=False)
    control_version:Mapped[int]=mapped_column(Integer,nullable=False)
    container_id:Mapped[str]=mapped_column(String(100),nullable=False)
    status:Mapped[str]=mapped_column(String(30),nullable=False)
    created_at:Mapped[datetime]=mapped_column(DateTime(timezone=True),nullable=False)


class NashrAgentTaskModel(Base):
    """Owner-confirmed bounded internal plan, no external effects or AI calls."""
    __tablename__='nashr_agent_tasks'
    id:Mapped[UUID]=mapped_column(PGUUID(as_uuid=True),primary_key=True,default=uuid4)
    request_key:Mapped[str]=mapped_column(String(100),nullable=False,unique=True)
    request_text:Mapped[str]=mapped_column(Text,nullable=False)
    plan_hash:Mapped[str]=mapped_column(String(64),nullable=False)
    plan:Mapped[dict]=mapped_column(JSONB,nullable=False)
    state:Mapped[str]=mapped_column(String(30),nullable=False)
    cursor:Mapped[int]=mapped_column(Integer,nullable=False,default=0)
    results:Mapped[list]=mapped_column(JSONB,nullable=False,default=list)
    created_at:Mapped[datetime]=mapped_column(DateTime(timezone=True),nullable=False)
    updated_at:Mapped[datetime]=mapped_column(DateTime(timezone=True),nullable=False)


class SourceRegistrationModel(Base):
    __tablename__ = "source_registrations"
    __table_args__ = (UniqueConstraint("connector_kind", "locator", name="uq_source_registration_locator"),)
    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    connector_kind: Mapped[str] = mapped_column(String(40), nullable=False)
    locator: Mapped[str] = mapped_column(String(2000), nullable=False)
    display_name: Mapped[str] = mapped_column(String(300), nullable=False)
    active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    last_sync_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_sync_status: Mapped[str] = mapped_column(String(20), nullable=False, default="NEVER_RUN")
    last_error: Mapped[str | None] = mapped_column(String(500))
    last_item_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    consecutive_failures: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(__import__("datetime").timezone.utc))


class SourceItemModel(Base):
    __tablename__ = "source_items"
    __table_args__ = (UniqueConstraint("registration_id", "external_id", name="uq_source_item_external"),)
    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    registration_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), ForeignKey("source_registrations.id", ondelete="CASCADE"), nullable=False)
    external_id: Mapped[str] = mapped_column(String(2000), nullable=False)
    title: Mapped[str] = mapped_column(String(1000), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    content_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    mime_type: Mapped[str] = mapped_column(String(120), nullable=False)
    missing_upstream: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=lambda: datetime.now(__import__("datetime").timezone.utc))



class SourceUnitModel(Base):
    """A typed unit of knowledge cut from one imported source item. The reference is (item_id, span, item_sha256):
    the text must equal item.content[span_start:span_end] while the item still has that hash."""
    __tablename__ = "source_units"
    __table_args__ = (
        CheckConstraint("span_start >= 0 AND span_end > span_start", name="ck_source_units_span"),
        UniqueConstraint("item_id", "unit_type", "span_start", "span_end", name="uq_source_units_item_type_span"),
        Index("ix_source_units_item_id", "item_id"),
    )
    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    item_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), ForeignKey("source_items.id", ondelete="RESTRICT"), nullable=False)
    unit_type: Mapped[str] = mapped_column(String(41), nullable=False)
    text: Mapped[str] = mapped_column(Text, nullable=False)
    span_start: Mapped[int] = mapped_column(Integer, nullable=False)
    span_end: Mapped[int] = mapped_column(Integer, nullable=False)
    item_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())


class SourceUnitRelationModel(Base):
    __tablename__ = "source_unit_relations"
    __table_args__ = (
        CheckConstraint("from_unit_id <> to_unit_id", name="ck_source_unit_relations_not_self"),
        CheckConstraint("kind IN ('supports','contradicts','extends','duplicates','answers','derived_from')", name="ck_source_unit_relations_kind"),
        UniqueConstraint("from_unit_id", "to_unit_id", "kind", name="uq_source_unit_relation"),
        Index("ix_source_unit_relations_to", "to_unit_id"),
    )
    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4)
    from_unit_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), ForeignKey("source_units.id", ondelete="CASCADE"), nullable=False)
    to_unit_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), ForeignKey("source_units.id", ondelete="CASCADE"), nullable=False)
    kind: Mapped[str] = mapped_column(String(20), nullable=False)
    cross_source: Mapped[bool] = mapped_column(Boolean, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
