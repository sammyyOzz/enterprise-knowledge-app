"""
Create (or repair) a demo organization, admin user and workspace. Idempotent.
The admin password is synchronized with the configured value on every run.

    docker compose exec api python -m api.scripts.seed

The admin's password comes from SEED_ADMIN_PASSWORD (default below). Development only:
in a real deployment people sign up through the app.
"""

import os

from sqlalchemy import select

import api.models  # noqa: F401  (registers all models)
from api.auth.passwords import hash_password, verify_password
from api.core.database import SessionLocal
from api.enums.enums import UserRole, WorkspaceRole
from api.models.organization import Organization
from api.models.user import User
from api.models.workspace import Workspace
from api.models.workspace_member import WorkspaceMember

ORG_SLUG = "demo"
USER_EMAIL = "admin@example.com"
WORKSPACE_NAME = "Default Workspace"
# Holds only the demo pack, so evaluation numbers never depend on what else was uploaded.
EVAL_WORKSPACE_NAME = "Evaluation"
# The same pack, re-embedded the original way (no document name), to measure the baseline.
EVAL_BASELINE_WORKSPACE_NAME = "Evaluation (baseline)"
DEFAULT_PASSWORD = "password"


def main() -> None:
    password = os.environ.get("SEED_ADMIN_PASSWORD", DEFAULT_PASSWORD)
    with SessionLocal() as db:
        org = db.scalar(select(Organization).where(Organization.slug == ORG_SLUG))
        if org is None:
            org = Organization(name="Demo Organization", slug=ORG_SLUG)
            db.add(org)
            db.flush()

        user = db.scalar(select(User).where(User.email == USER_EMAIL))
        if user is None:
            user = User(
                organization_id=org.id,
                email=USER_EMAIL,
                hashed_password=hash_password(password),
                full_name="Demo Admin",
                role=UserRole.ADMIN,
            )
            db.add(user)
            db.flush()
        elif not verify_password(user.hashed_password, password):
            user.hashed_password = hash_password(password)

        workspace = _owned_workspace(db, org, user, WORKSPACE_NAME)
        eval_workspace = _owned_workspace(db, org, user, EVAL_WORKSPACE_NAME)
        baseline_workspace = _owned_workspace(db, org, user, EVAL_BASELINE_WORKSPACE_NAME)

        db.commit()
        print(f"Sign in with  {USER_EMAIL}  /  {password}")
        print(f"workspace_id = {workspace.id}")
        print(f"evaluation workspace_id = {eval_workspace.id}  (upload only the demo pack here)")
        print(f"baseline evaluation workspace_id = {baseline_workspace.id}  "
              "(demo pack, then reembed --no-document-name)")


def _owned_workspace(db, org: Organization, user: User, name: str) -> Workspace:
    workspace = db.scalar(
        select(Workspace).where(Workspace.organization_id == org.id, Workspace.name == name)
    )
    if workspace is None:
        workspace = Workspace(organization_id=org.id, name=name)
        db.add(workspace)
        db.flush()
    if db.get(WorkspaceMember, (workspace.id, user.id)) is None:
        db.add(WorkspaceMember(workspace_id=workspace.id, user_id=user.id, role=WorkspaceRole.OWNER))
    return workspace


if __name__ == "__main__":
    main()