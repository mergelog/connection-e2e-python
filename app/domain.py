"""Shared input and storage primitives, independent of router registration."""
import os
from datetime import date
from typing import Literal

import psycopg
from fastapi import HTTPException
from psycopg.rows import dict_row
from pydantic import BaseModel, ConfigDict, Field


def connect():
    return psycopg.connect(os.environ['DATABASE_URL'], row_factory=dict_row)


class TaskInput(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    title: str = Field(min_length=1, max_length=150)
    description: str = Field(default='', max_length=2000)
    status: Literal['todo', 'doing', 'done'] = 'todo'
    priority: Literal['low', 'medium', 'high'] = 'medium'
    due_date: date | None = None


def project_or_404(db, project_id):
    project = db.execute('SELECT * FROM projects WHERE id = %s', (project_id,)).fetchone()
    if project is None:
        raise HTTPException(404, 'プロジェクトが見つかりません')
    return project
