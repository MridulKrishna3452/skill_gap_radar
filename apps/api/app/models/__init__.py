"""ORM models. Importing this package registers every table on Base.metadata."""

from app.models.analytics import GapReport, SkillDemandMonthly
from app.models.assistant import (
    AssistantConsent,
    AssistantMessage,
    AssistantSession,
    AssistantUsage,
)
from app.models.cowork import (
    CoworkAnnotation,
    CoworkConsent,
    CoworkRequirement,
    CoworkSession,
    CoworkSuggestion,
    CoworkSuggestionEvent,
    CoworkSuggestionEvidence,
    CoworkUserFact,
    CoworkVersion,
)
from app.models.curriculum import (
    Course,
    CourseUnit,
    CurriculumDocument,
    Program,
    UnitSkill,
    University,
)
from app.models.forecasting import ForecastPoint, ForecastRun, SkillForecast
from app.models.jobs import Company, IngestionRun, JobPosting, JobSource, PostingSkill
from app.models.learning import (
    LearningResource,
    LearningRoadmap,
    RoadmapItem,
    RoadmapItemResource,
    RoadmapMilestone,
    RoadmapProgressEvent,
    SkillDevelopmentEvidence,
    SkillLearningResource,
    SkillPrerequisite,
)
from app.models.rag import RagChunk, RagDocument
from app.models.resumes import PostingEmbedding, Resume
from app.models.taxonomy import LearningContent, Role, RoleSkill, Skill, SkillAlias
from app.models.users import (
    AuditLog,
    FacultyProgramAssignment,
    RefreshToken,
    StudentProfile,
    User,
    UserSkill,
)

__all__ = [
    "AssistantConsent",
    "AssistantMessage",
    "AssistantSession",
    "AssistantUsage",
    "AuditLog",
    "Company",
    "Course",
    "CourseUnit",
    "CoworkAnnotation",
    "CoworkConsent",
    "CoworkRequirement",
    "CoworkSession",
    "CoworkSuggestion",
    "CoworkSuggestionEvent",
    "CoworkSuggestionEvidence",
    "CoworkUserFact",
    "CoworkVersion",
    "CurriculumDocument",
    "FacultyProgramAssignment",
    "ForecastPoint",
    "ForecastRun",
    "GapReport",
    "IngestionRun",
    "JobPosting",
    "JobSource",
    "LearningContent",
    "LearningResource",
    "LearningRoadmap",
    "PostingEmbedding",
    "PostingSkill",
    "Program",
    "RagChunk",
    "RagDocument",
    "RefreshToken",
    "Resume",
    "RoadmapItem",
    "RoadmapItemResource",
    "RoadmapMilestone",
    "RoadmapProgressEvent",
    "Role",
    "RoleSkill",
    "Skill",
    "SkillAlias",
    "SkillDemandMonthly",
    "SkillDevelopmentEvidence",
    "SkillForecast",
    "SkillLearningResource",
    "SkillPrerequisite",
    "StudentProfile",
    "UnitSkill",
    "University",
    "User",
    "UserSkill",
]
