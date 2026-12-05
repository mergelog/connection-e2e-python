"""Project/task API. DATABASE_URL must point to a disposable PostgreSQL DB for E2E."""
import os
from contextlib import asynccontextmanager
from datetime import date
from pathlib import Path
from typing import Literal
from uuid import UUID, uuid4

import psycopg
from fastapi import FastAPI, HTTPException, Query, Response
from psycopg.rows import dict_row
from pydantic import BaseModel, ConfigDict, Field


def connect():
    return psycopg.connect(os.environ["DATABASE_URL"], row_factory=dict_row)


@asynccontextmanager
async def lifespan(app: FastAPI):
    with connect() as db:
        db.execute(Path(__file__).with_name("schema.sql").read_text())
    yield


app = FastAPI(title="Connection E2E API", lifespan=lifespan)


class ProjectInput(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    name: str = Field(min_length=1, max_length=100)
    description: str = Field(default="", max_length=1000)


class TaskInput(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    title: str = Field(min_length=1, max_length=150)
    description: str = Field(default="", max_length=2000)
    status: Literal["todo", "doing", "done"] = "todo"
    priority: Literal["low", "medium", "high"] = "medium"
    due_date: date | None = None


def project_or_404(db, project_id: UUID):
    project = db.execute("SELECT * FROM projects WHERE id = %s", (project_id,)).fetchone()
    if project is None:
        raise HTTPException(404, "プロジェクトが見つかりません")
    return project


@app.get("/api/health")
def health():
    with connect() as db:
        db.execute("SELECT 1")
    return {"status": "ok"}


@app.get("/api/projects")
def list_projects():
    with connect() as db:
        return db.execute("SELECT * FROM projects ORDER BY created_at, id").fetchall()


@app.post("/api/projects", status_code=201)
def create_project(body: ProjectInput):
    with connect() as db:
        return db.execute(
            "INSERT INTO projects(id, name, description) VALUES (%s, %s, %s) RETURNING *",
            (uuid4(), body.name, body.description),
        ).fetchone()


@app.get("/api/projects/{project_id}")
def get_project(project_id: UUID):
    with connect() as db:
        return project_or_404(db, project_id)


@app.delete("/api/projects/{project_id}", status_code=204)
def delete_project(project_id: UUID):
    with connect() as db:
        project_or_404(db, project_id)
        db.execute("DELETE FROM projects WHERE id = %s", (project_id,))
    return Response(status_code=204)


@app.get("/api/projects/{project_id}/tasks")
def list_tasks(
    project_id: UUID,
    q: str = Query(default="", max_length=150),
    status: Literal["todo", "doing", "done"] | None = None,
    priority: Literal["low", "medium", "high"] | None = None,
    sort: Literal["created", "title", "priority"] = "created",
):
    clauses, params = ["project_id = %s"], [project_id]
    if q:
        clauses.append("strpos(lower(title), lower(%s)) > 0")
        params.append(q)
    if status:
        clauses.append("status = %s")
        params.append(status)
    if priority:
        clauses.append("priority = %s")
        params.append(priority)
    ordering = {
        "created": "created_at, id",
        "title": "title, id",
        "priority": "CASE priority WHEN 'high' THEN 0 WHEN 'medium' THEN 1 ELSE 2 END, created_at, id",
    }[sort]
    with connect() as db:
        project_or_404(db, project_id)
        return db.execute(
            f"SELECT * FROM tasks WHERE {' AND '.join(clauses)} ORDER BY {ordering}", params
        ).fetchall()


@app.post("/api/projects/{project_id}/tasks", status_code=201)
def create_task(project_id: UUID, body: TaskInput):
    with connect() as db:
        project_or_404(db, project_id)
        return db.execute(
            """INSERT INTO tasks(id, project_id, title, description, status, priority, due_date)
               VALUES (%s, %s, %s, %s, %s, %s, %s) RETURNING *""",
            (uuid4(), project_id, body.title, body.description, body.status, body.priority, body.due_date),
        ).fetchone()


@app.put("/api/projects/{project_id}/tasks/{task_id}")
def update_task(project_id: UUID, task_id: UUID, body: TaskInput):
    with connect() as db:
        row = db.execute(
            """UPDATE tasks SET title=%s, description=%s, status=%s, priority=%s, due_date=%s
               WHERE project_id=%s AND id=%s RETURNING *""",
            (body.title, body.description, body.status, body.priority, body.due_date, project_id, task_id),
        ).fetchone()
        if row is None:
            raise HTTPException(404, "タスクが見つかりません")
        return row


@app.delete("/api/projects/{project_id}/tasks/{task_id}", status_code=204)
def delete_task(project_id: UUID, task_id: UUID):
    with connect() as db:
        row = db.execute(
            "DELETE FROM tasks WHERE project_id=%s AND id=%s RETURNING id", (project_id, task_id)
        ).fetchone()
        if row is None:
            raise HTTPException(404, "タスクが見つかりません")
    return Response(status_code=204)
