# Catalogue des routes relevées statiquement

Les signatures lient les paramètres et dépendances. Les corps des handlers et les modèles Pydantic font foi pour les réponses et erreurs.

## [main.py](../../apps/control-center/app/main.py)

- `POST /api/login` → `login(request: Request, response: Response)`
- `POST /api/logout` → `logout(request: Request, response: Response, session=Depends(authenticated))`
- `GET /api/state` → `state(session=Depends(authenticated))`
- `GET /api/events` → `events(session=Depends(authenticated))`
- `PUT /api/settings` → `update_settings(request: Request, session=Depends(authenticated))`
- `GET /` → `index()`

## [main.py](../../apps/investigation-board/board/main.py)

- `POST /api/v1/login` → `login(request: Request, response: Response, background: BackgroundTasks)`
- `POST /api/v1/logout` → `logout(request: Request, response: Response, session=Depends(auth.authenticated))`
- `GET /api/v1/me` → `profile(session=Depends(auth.authenticated))`
- `GET /api/v1/health` → `health(session=Depends(auth.authenticated))`
- `GET /` → `index(request: Request)`
- `POST /internal/backup` → `scheduled_backup(request: Request)`

## [routes.py](../../apps/investigation-board/board/routes.py)

- `GET /api/v1/cases` → `cases(mode: str=Query('active', regex='^(active|archived|trash|all)$'), session=Depends(authenticated))`
- `POST /api/v1/cases` → `new_case(payload: CreateCase, session=Depends(authenticated))`
- `GET /api/v1/cases/{case_id}` → `case_detail(case_id: UUID, session=Depends(authenticated))`
- `PATCH /api/v1/cases/{case_id}` → `update_case(case_id: UUID, payload: Patch, session=Depends(authenticated))`
- `POST /api/v1/cases/{case_id}/trash` → `trash_case(case_id: UUID, payload: ControlledDelete, session=Depends(authenticated))`
- `POST /api/v1/cases/{case_id}/restore` → `restore_case(case_id: UUID, payload: Versioned, session=Depends(authenticated))`
- `GET /api/v1/cases/{case_id}/boards` → `boards(case_id: UUID, include_deleted: bool=False, session=Depends(authenticated))`
- `POST /api/v1/cases/{case_id}/boards` → `new_board(case_id: UUID, payload: BoardCreate, session=Depends(authenticated))`
- `GET /api/v1/boards/{board_id}` → `board_detail(board_id: UUID, session=Depends(authenticated))`
- `PUT /api/v1/boards/{board_id}` → `update_board(board_id: UUID, payload: BoardUpdate, session=Depends(authenticated))`
- `POST /api/v1/boards/{board_id}/trash` → `trash_board(board_id: UUID, payload: Versioned, session=Depends(authenticated))`
- `POST /api/v1/boards/{board_id}/restore` → `restore_board(board_id: UUID, payload: Versioned, session=Depends(authenticated))`
- `GET /api/v1/cases/{case_id}/entities` → `entities(case_id: UUID, deleted: bool=False, session=Depends(authenticated))`
- `POST /api/v1/cases/{case_id}/entities` → `new_entity(case_id: UUID, payload: CreateEntity, session=Depends(authenticated))`
- `GET /api/v1/entities/{entity_id}` → `entity_detail(entity_id: UUID, session=Depends(authenticated))`
- `PATCH /api/v1/entities/{entity_id}` → `update_entity(entity_id: UUID, payload: Patch, session=Depends(authenticated))`
- `POST /api/v1/entities/{entity_id}/trash` → `trash_entity(entity_id: UUID, payload: Versioned, session=Depends(authenticated))`
- `POST /api/v1/entities/{entity_id}/restore` → `restore_entity(entity_id: UUID, payload: Versioned, session=Depends(authenticated))`
- `GET /api/v1/cases/{case_id}/relations` → `relations(case_id: UUID, session=Depends(authenticated))`
- `POST /api/v1/cases/{case_id}/relations` → `new_relation(case_id: UUID, payload: RelationCreate, session=Depends(authenticated))`
- `GET /api/v1/relations/{relation_id}` → `relation_detail(relation_id: UUID, session=Depends(authenticated))`
- `PATCH /api/v1/relations/{relation_id}` → `update_relation(relation_id: UUID, payload: Patch, session=Depends(authenticated))`
- `POST /api/v1/relations/{relation_id}/trash` → `trash_relation(relation_id: UUID, payload: Versioned, session=Depends(authenticated))`
- `GET /api/v1/entities/{entity_id}/comments` → `comments(entity_id: UUID, session=Depends(authenticated))`
- `POST /api/v1/entities/{entity_id}/comments` → `new_comment(entity_id: UUID, payload: CommentCreate, session=Depends(authenticated))`
- `GET /api/v1/cases/{case_id}/activity` → `activity(case_id: UUID, entity_id: UUID=None, limit: int=Query(200, ge=1, le=1000), session=Depends(authenticated))`
- `GET /api/v1/cases/{case_id}/search` → `search(case_id: UUID, q: str=Query('', max_length=240), session=Depends(authenticated))`
- `POST /api/v1/cases/{case_id}/imports/observations` → `import_observations(case_id: UUID, payload: ObservationImport, session=Depends(authenticated))`

## [backup_routes.py](../../apps/investigation-board/board/backup_routes.py)

- `GET /api/v1/backups` → `backups(session=Depends(authenticated))`
- `POST /api/v1/backups` → `create_backup(payload: Mutation, background: BackgroundTasks, session=Depends(authenticated))`
- `GET /api/v1/backups/{backup_id}/download` → `download_backup(backup_id: UUID, session=Depends(authenticated))`
