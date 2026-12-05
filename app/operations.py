"""Project operations: atomic imports/batches and optimistic notes."""
import csv
import io
import json
import os
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from uuid import UUID, uuid4

from fastapi import APIRouter, HTTPException, Response
from pydantic import BaseModel, Field, ValidationError

from .main import TaskInput, connect, project_or_404

router = APIRouter(prefix='/api/projects/{project_id}')


class NotesInput(BaseModel):
    body: str = Field(max_length=2000)
    version: int = Field(ge=0)


class BatchInput(BaseModel):
    ids: list[UUID] = Field(min_length=1, max_length=100)
    status: str = Field(pattern='^(todo|doing|done)$')


class ImportInput(BaseModel):
    content: str = Field(min_length=1, max_length=100000)


class SourceInput(BaseModel):
    source: str = Field(min_length=1, max_length=120, pattern=r'^[\w-]+$')


@router.get('/notes')
def notes(project_id: UUID):
    with connect() as db:
        project_or_404(db, project_id)
        return db.execute('SELECT body, version FROM project_notes WHERE project_id=%s',
                          (project_id,)).fetchone() or {'body': '', 'version': 0}


@router.put('/notes')
def save_notes(project_id: UUID, body: NotesInput):
    with connect() as db:
        project_or_404(db, project_id)
        db.execute('INSERT INTO project_notes(project_id) VALUES (%s) ON CONFLICT DO NOTHING', (project_id,))
        row = db.execute('UPDATE project_notes SET body=%s, version=version+1 '
                         'WHERE project_id=%s AND version=%s RETURNING body, version',
                         (body.body, project_id, body.version)).fetchone()
        if row is None:
            raise HTTPException(409, '別の画面で更新されました。再取得して確認してください。')
        return row


@router.post('/batch-status')
def batch_status(project_id: UUID, body: BatchInput):
    if len(set(body.ids)) != len(body.ids):
        raise HTTPException(422, '同じタスクを重複指定できません')
    with connect() as db:
        project_or_404(db, project_id)
        rows = db.execute('SELECT id FROM tasks WHERE project_id=%s AND id=ANY(%s) FOR UPDATE',
                          (project_id, body.ids)).fetchall()
        if len(rows) != len(body.ids):
            raise HTTPException(404, '選択したタスクが見つかりません')
        db.execute('UPDATE tasks SET status=%s WHERE project_id=%s AND id=ANY(%s)',
                   (body.status, project_id, body.ids))
        return {'count': len(rows)}


def insert_tasks(db, project_id, tasks):
    for task in tasks:
        db.execute('INSERT INTO tasks(id,project_id,title,description,status,priority,due_date) '
                   'VALUES (%s,%s,%s,%s,%s,%s,%s)',
                   (uuid4(), project_id, task.title, task.description, task.status, task.priority, task.due_date))


@router.post('/import-csv')
def import_csv(project_id: UUID, body: ImportInput):
    try:
        reader = csv.DictReader(io.StringIO(body.content.lstrip('\ufeff')), strict=True)
        if reader.fieldnames != ['title', 'description', 'status', 'priority', 'due_date']:
            raise ValueError('columns')
        tasks = []
        for row in reader:
            if None in row or any(value is None for value in row.values()):
                raise ValueError('columns')
            tasks.append(TaskInput(**{**row, 'due_date': row['due_date'] or None}))
            if len(tasks) > 100:
                raise ValueError('too many rows')
        if not tasks:
            raise ValueError('empty')
    except (ValueError, ValidationError, csv.Error):
        raise HTTPException(422, 'CSVの列・値を確認してください（1〜100件）')
    with connect() as db:
        project_or_404(db, project_id)
        insert_tasks(db, project_id, tasks)
    return {'count': len(tasks)}


@router.get('/export-csv')
def export_csv(project_id: UUID):
    with connect() as db:
        project_or_404(db, project_id)
        tasks = db.execute('SELECT title, description, status, priority, due_date FROM tasks '
                           'WHERE project_id=%s ORDER BY created_at,id', (project_id,)).fetchall()
    stream = io.StringIO(newline='')
    writer = csv.DictWriter(stream, fieldnames=['title', 'description', 'status', 'priority', 'due_date'])
    writer.writeheader()
    writer.writerows(tasks)
    return Response(stream.getvalue(), media_type='text/csv; charset=utf-8',
                    headers={'Content-Disposition': 'attachment; filename="tasks.csv"'})


@router.post('/external-import')
def external_import(project_id: UUID, body: SourceInput):
    base = os.environ.get('EXTERNAL_API_URL')
    if not base:
        raise HTTPException(503, '外部連携が設定されていません')
    with connect() as db:
        project_or_404(db, project_id)
    request = Request(base.rstrip('/') + '/catalog?' + urlencode({'source': body.source}),
                      headers={'X-Project-ID': str(project_id)})
    try:
        with urlopen(request, timeout=5) as response:
            raw = response.read(100001)
        if len(raw) > 100000:
            raise ValueError('response too large')
        data = json.loads(raw)
        if not isinstance(data, list) or len(data) > 100:
            raise ValueError('invalid catalog')
        tasks = []
        remote_ids = set()
        for item in data:
            if not isinstance(item, dict) or not isinstance(item.get('id'), str) or item['id'] in remote_ids:
                raise ValueError('invalid remote id')
            remote_ids.add(item['id'])
            tasks.append(TaskInput(**{key: value for key, value in item.items() if key != 'id'}))
    except HTTPError as error:
        raise HTTPException(502, f'外部サービスエラー（{error.code}）。再試行できます。')
    except (TimeoutError, URLError):
        raise HTTPException(504, '外部サービスが応答しません。再試行できます。')
    except (ValueError, TypeError, ValidationError):
        raise HTTPException(502, '外部サービスのデータ形式が不正です。')
    with connect() as db:
        # Serialize only the commit, never the external HTTP wait.
        db.execute('SELECT id FROM projects WHERE id=%s FOR UPDATE', (project_id,))
        project_or_404(db, project_id)
        imported = db.execute('INSERT INTO external_imports(project_id,source) VALUES (%s,%s) '
                              'ON CONFLICT DO NOTHING RETURNING source', (project_id, body.source)).fetchone()
        if imported:
            insert_tasks(db, project_id, tasks)
    return {'count': len(tasks) if imported else 0, 'already_imported': not bool(imported)}
