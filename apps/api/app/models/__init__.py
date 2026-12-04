"""ORM models. Importing this package registers every table on Base.metadata."""

from app.models.analytics import GapReport, SkillDemandMonthly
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
from app.models.jobs import Company, IngestionRun, JobPosting, JobSource, PostingSkill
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
    "GapReport",
    "IngestionRun",
    "JobPosting",
    "JobSource",
    "LearningContent",
    "PostingEmbedding",
    "PostingSkill",
    "Program",
    "RefreshToken",
    "Resume",
    "Role",
    "RoleSkill",
    "Skill",
    "SkillAlias",
    "SkillDemandMonthly",
    "StudentProfile",
    "UnitSkill",
    "University",
    "User",
    "UserSkill",
]
