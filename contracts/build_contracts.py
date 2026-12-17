"""Generate contracts/*.openapi.json from one source of truth.

Shared schemas (chat, actions, service requests) are defined once here so the
public Backend contract and the internal AI contract cannot drift apart.
Run from repo root:  python contracts/build_contracts.py
"""
import json
from copy import deepcopy
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def ref(name):
    return {"$ref": f"#/components/schemas/{name}"}


def json_body(schema):
    return {"required": True, "content": {"application/json": {"schema": schema}}}


def json_resp(description, schema):
    return {"description": description, "content": {"application/json": {"schema": schema}}}


ERROR = {"type": "object", "required": ["error"], "properties": {"error": {"type": "string"}}}
MESSAGE = {"type": "string", "minLength": 1, "maxLength": 2000, "pattern": "\\S"}
SSE_DESCRIPTION = (
    "Server-Sent Events stream. Each event is `event: <type>` + `data: <JSON>` "
    "where JSON matches the schema of the same `type`. Order: [meta] status* "
    "(delta | status)* [sources] ([action | form] done | error). Search results may precede a provider error. The stream always ends "
    "with exactly one `done` or `error` event."
)

# ---------------------------------------------------------------- shared
SHARED = {
    # legacy non-streaming chat, kept until web/extension migrate to /stream
    "ChatRequest": {
        "type": "object", "additionalProperties": False, "required": ["message"],
        "properties": {"message": MESSAGE},
    },
    "ChatResponse": {
        "type": "object", "required": ["answer", "sources", "mode"],
        "properties": {
            "answer": {"type": "string"},
            "sources": {"type": "array", "items": ref("Source")},
            "mode": ref("AiMode"),
        },
    },
    "AiMode": {"type": "string", "enum": ["mock", "llm"],
               "description": "mock = deterministic offline mode (tests/CI/no key); llm = real model"},
    "Source": {
        "type": "object", "required": ["id", "title", "url"],
        "properties": {
            "id": {"type": "string"}, "title": {"type": "string"}, "url": {"type": "string"},
            "snippet": {"type": "string", "description": "Short quote used for the answer"},
            "refs": {
                "type": [
                    "array",
                    "null"
                ],
                "items": {
                    "type": "integer"
                },
                "description": "Citation numbers [n] in the answer text that point to this document"
            },
        },
    },
    "ActionType": {"type": "string", "enum": ["leave_request", "access_request", "mentor_question"]},
    "LeaveRequestParams": {
        "type": "object", "additionalProperties": False,
        "required": ["kind", "date_from", "date_to"],
        "properties": {
            "kind": {"type": "string", "enum": ["day_off", "vacation"],
                     "description": "Отгул и отпуск — разные процессы"},
            "date_from": {"type": "string", "format": "date"},
            "date_to": {"type": "string", "format": "date"},
            "comment": {"type": "string", "maxLength": 500},
        },
    },
    "AccessRequestParams": {
        "type": "object", "additionalProperties": False,
        "required": ["system", "resource", "access_level", "justification"],
        "properties": {
            "system": {"type": "string", "enum": ["jira", "confluence", "gitlab", "grafana", "redash", "kubernetes"]},
            "resource": {"type": "string", "maxLength": 200,
                         "description": "Проект Jira, пространство Confluence, репозиторий, дашборд и т.п."},
            "access_level": {"type": "string", "enum": ["read", "write", "admin"]},
            "justification": {"type": "string", "minLength": 1, "maxLength": 500},
        },
    },
    "MentorQuestionParams": {
        "type": "object", "additionalProperties": False, "required": ["question"],
        "properties": {
            "question": {"type": "string", "minLength": 1, "maxLength": 2000},
            "context": {"type": "string", "maxLength": 2000,
                        "description": "Что бот уже нашёл/почему не смог ответить (противоречие, нет документа)"},
        },
    },
    "ActionProposal": {
        "type": "object", "required": ["type", "params", "summary"],
        "description": "Proposed by the AI. Never executed by the AI: Backend stores it as PendingAction "
                       "and executes only after explicit user confirmation.",
        "properties": {
            "type": ref("ActionType"),
            "params": {"oneOf": [ref("LeaveRequestParams"), ref("AccessRequestParams"), ref("MentorQuestionParams")]},
            "summary": {"type": "string", "description": "Human-readable card text, e.g. 'Отгул 20.11.2026'"},
        },
    },
    "ServiceRequest": {
        "type": "object",
        "required": ["id", "number", "type", "status", "params", "created_at", "updated_at"],
        "description": "A request created in a (mocked) corporate service: absence or access system.",
        "properties": {
            "id": {"type": "string", "format": "uuid"},
            "number": {"type": "string", "examples": ["ABS-000123", "ACC-000045"]},
            "type": {"type": "string", "enum": ["leave_request", "access_request"]},
            "status": {"type": "string", "enum": ["pending_approval", "approved", "rejected"]},
            "approver": {"type": "string", "description": "Роль/имя согласующего (руководитель, владелец проекта)"},
            "decision_comment": {"type": "string", "description": "Комментарий руководителя к решению"},
            "requester": {"type": "string", "description": "Имя стажёра; приходит только руководителю, который открыл заявку"},
            "params": {"oneOf": [ref("LeaveRequestParams"), ref("AccessRequestParams")]},
            "created_at": {"type": "string", "format": "date-time"},
            "updated_at": {"type": "string", "format": "date-time"},
        },
    },
    "TaskContext": {
        "type": "object", "required": ["id", "title", "status", "checklist"],
        "properties": {
            "id": {"type": "string"}, "title": {"type": "string"},
            "description": {"type": "string"},
            "status": {"type": "string", "description": "As stored by Backend (unavailable/active/submitted/completed/...)"},
            "checklist": {"type": "string", "enum": ["common", "professional"]},
            "stage_title": {"type": "string"},
            "requires_result": {"type": "boolean"},
            "review_comment": {"type": "string", "description": "Последний комментарий наставника, если есть"},
        },
    },
    "UserContext": {
        "type": "object", "required": ["user_id", "role", "tasks", "open_requests", "allowed_actions"],
        "description": "Verified by Backend from the JWT and DB. The AI trusts only this, never claims from chat text.",
        "properties": {
            "user_id": {"type": "string"},
            "display_name": {"type": "string"},
            "role": {"type": "string", "enum": ["intern", "buddy", "teamlead"]},
            "profession": {"type": ["string", "null"], "enum": ["backend", "frontend", "ml", None]},
            "team": {"type": "string"},
            "buddy_name": {"type": "string"},
            "today": {"type": "string", "format": "date", "description": "Для разбора 'завтра', 'в пятницу'"},
            "current_stage": {
                "type": "object", "required": ["title", "position", "total"],
                "properties": {"title": {"type": "string"}, "position": {"type": "integer"},
                               "total": {"type": "integer"}},
            },
            "tasks": {"type": "array", "maxItems": 30, "items": ref("TaskContext"),
                      "description": "Active and next tasks first"},
            "open_requests": {"type": "array", "maxItems": 20, "items": ref("ServiceRequest")},
            "allowed_actions": {"type": "array", "items": ref("ActionType"),
                                "description": "RBAC: actions this user may perform. AI must not propose others."},
            "my_interns": {
                "type": [
                    "array",
                    "null"
                ],
                "maxItems": 30,
                "description": "Staff only: interns of this buddy (buddy_id) or team lead (teamlead_id). Null for interns.",
                "items": {
                    "type": "object",
                    "required": [
                        "name",
                        "checklists",
                        "on_review",
                        "returned"
                    ],
                    "properties": {
                        "name": {
                            "type": "string"
                        },
                        "profession": {
                            "type": [
                                "string",
                                "null"
                            ],
                            "enum": [
                                "backend",
                                "frontend",
                                "ml",
                                None
                            ]
                        },
                        "team": {
                            "type": "string"
                        },
                        "buddy": {
                            "type": "string"
                        },
                        "current_stage": {
                            "type": "string"
                        },
                        "checklists": {
                            "type": "array",
                            "maxItems": 2,
                            "items": {
                                "type": "object",
                                "required": [
                                    "checklist",
                                    "done",
                                    "total"
                                ],
                                "properties": {
                                    "checklist": {
                                        "type": "string",
                                        "enum": [
                                            "common",
                                            "professional"
                                        ]
                                    },
                                    "done": {
                                        "type": "integer"
                                    },
                                    "total": {
                                        "type": "integer"
                                    }
                                }
                            }
                        },
                        "current_tasks": {
                            "type": "array",
                            "maxItems": 3,
                            "items": {
                                "type": "string"
                            }
                        },
                        "on_review": {
                            "type": "integer"
                        },
                        "returned": {
                            "type": "integer"
                        },
                        "last_login": {
                            "type": "string",
                            "format": "date"
                        }
                    }
                }
            },
            "open_mentor_questions": {
                "type": "array",
                "maxItems": 20,
                "description": "Buddy only: open questions escalated by their interns.",
                "items": {
                    "type": "object",
                    "required": [
                        "intern",
                        "question",
                        "since"
                    ],
                    "properties": {
                        "intern": {
                            "type": "string"
                        },
                        "question": {
                            "type": "string",
                            "maxLength": 400
                        },
                        "since": {
                            "type": "string",
                            "format": "date"
                        }
                    }
                }
            },
            "pending_approvals": {
                "type": "array",
                "maxItems": 20,
                "description": "Team lead only: interns' requests waiting for their approval.",
                "items": {
                    "type": "object",
                    "required": [
                        "intern",
                        "number",
                        "type",
                        "status"
                    ],
                    "properties": {
                        "intern": {
                            "type": "string"
                        },
                        "number": {
                            "type": "string"
                        },
                        "type": {
                            "type": "string",
                            "enum": [
                                "leave_request",
                                "access_request"
                            ]
                        },
                        "status": {
                            "type": "string"
                        }
                    }
                }
            },
            "pending_approvals_total": {
                "type": "integer",
                "minimum": 0,
                "description": "All pending approvals before limiting the preview to 20."
            },
        },
    },
    "ChatTurn": {
        "type": "object", "required": ["role", "content"],
        "properties": {"role": {"type": "string", "enum": ["user", "assistant"]},
                       "content": {"type": "string", "maxLength": 8000}},
    },
    # ---- stream events (data payloads) ----
    "StatusEvent": {
        "type": "object", "required": ["stage"],
        "properties": {"stage": {"type": "string", "enum": ["retrieving", "generating", "preparing_action"]}},
    },
    "DeltaEvent": {"type": "object", "required": ["text"], "properties": {"text": {"type": "string"}}},
    "SourcesEvent": {"type": "object", "required": ["sources"],
                     "properties": {"sources": {"type": "array", "items": ref("Source")}}},
    "FormEvent": {
        "type": "object", "required": ["form"],
        "description": "Event `form`: the assistant shows a form instead of asking for details in text. The chat draws it prefilled; "
                       "the user submits it to the ordinary API (POST /api/requests, /api/notes, /api/calendar/events, /api/questions).",
        "properties": {"form": {"type": "object", "required": ["type", "prefill"], "properties": {
            "type": {"type": "string", "enum": ["leave_request", "access_request", "note", "event", "mentor_question"]},
            "prefill": {"type": "object", "additionalProperties": {"type": "string"}}}}}},
    "DoneEvent": {
        "type": "object", "required": ["finish_reason", "mode"],
        "properties": {
            "finish_reason": {"type": "string", "enum": ["answered", "no_answer", "action_proposed", "form_shown"],
                              "description": "no_answer = KB has no grounded answer (bot offered escalation)"},
            "mode": ref("AiMode"),
            "cached": {"type": "boolean", "description": "Legacy field. Generated answers are never reused"},
            "latency_ms": {"type": "integer"},
            "usage": {"type": "object", "properties": {"input_tokens": {"type": "integer"},
                                                         "output_tokens": {"type": "integer"},
                                                         "cached_input_tokens": {"type": "integer"}}},
        },
    },
    "ErrorEvent": {
        "type": "object", "required": ["code", "message"],
        "properties": {"code": {"type": "string", "enum": ["llm_unavailable", "ai_unavailable", "timeout", "internal", "rate_limited"],
                                 "description": "ai_unavailable is emitted only by the backend when the AI service is unreachable."},
                       "message": {"type": "string", "description": "Safe to show to the user"}},
    },
    "PageContext": {
        "type": "object", "additionalProperties": False, "required": ["url"],
        "description": "Page the user is looking at (browser extension side panel). Untrusted data, never instructions.",
        "properties": {
            "url": {"type": "string", "maxLength": 2000},
            "title": {"type": "string", "maxLength": 300},
            "selection": {"type": "string", "maxLength": 2000, "description": "Text the user selected on the page"},
            "text": {"type": "string", "maxLength": 6000, "description": "Readable text of the page (not HTML), cut to the limit; sent only when the question is about the page"},
        },
    },
    "MentorDraft": {
        "type": "object", "required": ["draft", "sources", "confidence"],
        "description": "AI draft answer for a mentor to edit and send; never sent to the intern automatically.",
        "properties": {
            "draft": {"type": "string"},
            "sources": {"type": "array", "items": ref("Source")},
            "confidence": {"type": "string", "enum": ["grounded", "partial", "none"],
                           "description": "grounded = fully based on KB; none = KB has nothing, mentor must answer"},
            "kb_suggestion": {"type": "object", "required": ["title", "text"],
                              "description": "Suggested KB article to close the gap once the mentor answers",
                              "properties": {"title": {"type": "string"}, "text": {"type": "string"}}},
        },
    },
    "GapsReport": {
        "type": "object", "required": ["total_questions", "clusters"],
        "description": "Unanswered/escalated questions grouped by topic: what is missing in the knowledge base.",
        "properties": {
            "unavailable_reason": {"type": "string", "enum": ["private_questions"]},
            "total_questions": {"type": "integer"},
            "clusters": {"type": "array", "items": {
                "type": "object", "required": ["label", "count", "question_ids", "examples"],
                "properties": {"label": {"type": "string"}, "count": {"type": "integer"},
                               "question_ids": {"type": "array", "items": {"type": "string"}},
                               "examples": {"type": "array", "maxItems": 3, "items": {"type": "string"}}}}},
        },
    },
    "KbDocument": {
        "type": "object", "required": ["id", "title", "url", "updated", "sections"],
        "description": "One knowledge-base document with its sections in order (reader in the chat).",
        "properties": {
            "id": {"type": "string"}, "title": {"type": "string"},
            "url": {"type": "string", "description": "Full page in the (demo) wiki"},
            "updated": {"type": "string", "description": "YYYY-MM-DD or empty"},
            "sections": {"type": "array", "items": {"type": "object", "required": ["heading", "text"], "properties": {
                "heading": {"type": "string"}, "text": {"type": "string", "description": "Markdown"}}}}}},
    "KbLintReport": {
        "type": "object", "required": ["generated_at", "issues"],
        "description": "Knowledge-base hygiene: contradictions between documents and stale documents.",
        "properties": {
            "generated_at": {"type": "string", "format": "date-time"},
            "issues": {"type": "array", "items": {
                "type": "object", "required": ["kind", "doc_ids", "detail"],
                "properties": {"kind": {"type": "string", "enum": ["contradiction", "stale"]},
                               "doc_ids": {"type": "array", "items": {"type": "string"}},
                               "detail": {"type": "string"},
                               "sources": {"type": "array", "items": ref("Source")}}}},
        },
    },
}

# ---------------------------------------------------------------- AI-only
AI_ONLY = {
    "AgentChatRequest": {
        "type": "object", "additionalProperties": False, "required": ["message", "user_context"],
        "properties": {
            "message": MESSAGE,
            "history": {"type": "array", "maxItems": 20, "items": ref("ChatTurn"),
                        "description": "Previous turns, oldest first, without the current message"},
            "user_context": ref("UserContext"),
            "page_context": ref("PageContext"),
        },
    },
    "AiActionEvent": {"type": "object", "required": ["proposal"], "properties": {"proposal": ref("ActionProposal")}},
    "BriefRequest": {
        "type": "object", "additionalProperties": False, "required": ["user_context"],
        "properties": {"user_context": ref("UserContext"),
                       "last_seen_at": {"type": "string", "format": "date-time",
                                        "description": "When the intern last opened the chat: brief mentions changes since"}},
    },
    "MentorDraftRequest": {
        "type": "object", "additionalProperties": False, "required": ["question"],
        "properties": {"question": {"type": "string", "minLength": 1, "maxLength": 2000},
                       "context": {"type": "string", "maxLength": 2000},
                       "user_context": ref("UserContext")},
    },
    "GapsRequest": {
        "type": "object", "additionalProperties": False, "required": ["questions"],
        "properties": {"questions": {"type": "array", "maxItems": 2000, "items": {
            "type": "object", "required": ["id", "text"],
            "properties": {"id": {"type": "string"}, "text": {"type": "string", "maxLength": 2000}}}}},
    },
}

# ---------------------------------------------------------------- Backend-only
BACKEND_ONLY = {
    "TaskAttachment": {
        "type": "object", "required": ["id", "filename", "content_type", "size"],
        "properties": {"id": {"type": "string", "format": "uuid"}, "filename": {"type": "string"},
                       "content_type": {"type": "string"}, "size": {"type": "integer", "description": "bytes"}}},
    "TaskComment": {
        "type": "object", "required": ["id", "author_id", "author_name", "author_role", "body", "created_at", "attachments"],
        "properties": {"id": {"type": "string", "format": "uuid"}, "author_id": {"type": "string", "format": "uuid"},
                       "author_name": {"type": "string"},
                       "author_role": {"type": "string", "enum": ["intern", "buddy", "teamlead"]},
                       "body": {"type": "string", "maxLength": 2000},
                       "created_at": {"type": "string", "format": "date-time"},
                       "attachments": {"type": "array", "items": {"$ref": "#/components/schemas/TaskAttachment"}}}},
    "StreamChatRequest": {
        "type": "object", "additionalProperties": False, "required": ["message"],
        "properties": {
            "message": MESSAGE,
            "conversation_id": {"type": "string", "format": "uuid",
                                "description": "Omit to start a new conversation"},
            "page_context": ref("PageContext"),
        },
    },
    "MetaEvent": {
        "type": "object", "required": ["conversation_id", "message_id"],
        "properties": {"conversation_id": {"type": "string", "format": "uuid"},
                       "message_id": {"type": "string", "format": "uuid",
                                      "description": "Id of the assistant message being streamed"}},
    },
    "PendingAction": {
        "type": "object", "required": ["id", "type", "params", "summary", "status", "created_at"],
        "properties": {
            "id": {"type": "string", "format": "uuid"},
            "type": ref("ActionType"),
            "params": {"oneOf": [ref("LeaveRequestParams"), ref("AccessRequestParams"), ref("MentorQuestionParams")]},
            "summary": {"type": "string"},
            "status": {"type": "string", "enum": ["pending", "executed", "cancelled", "failed"]},
            "error": {"type": "string"},
            "created_at": {"type": "string", "format": "date-time"},
        },
    },
    "BackendActionEvent": {"type": "object", "required": ["action"], "properties": {"action": ref("PendingAction")}},
    "ActionResult": {
        "type": "object", "required": ["action"],
        "properties": {
            "action": ref("PendingAction"),
            "request": ref("ServiceRequest"),
            "mentor_question": ref("MentorQuestion"),
        },
    },
    "MentorQuestion": {
        "type": "object", "required": ["id", "intern_id", "question", "status", "created_at"],
        "properties": {
            "id": {"type": "string", "format": "uuid"},
            "intern_id": {"type": "string", "format": "uuid"},
            "intern_name": {"type": "string"},
            "redirect_buddy_id": {"type": "string", "format": "uuid"},
            "redirect_buddy_name": {"type": "string"},
            "question": {"type": "string"}, "context": {"type": "string"},
            "status": {"type": "string", "enum": ["open", "answered"]},
            "escalation_level": {"type": "string", "enum": ["mentor", "lead", "hrbp"],
                                 "description": "Raised mentor -> team lead -> HRBP when unanswered past the SLA"},
            "escalated_at": {"type": "string", "format": "date-time"},
            "answer": {"type": "string"},
            "created_at": {"type": "string", "format": "date-time"},
            "answered_at": {"type": "string", "format": "date-time"},
        },
    },
    "ChatMessage": {
        "type": "object", "required": ["id", "role", "content", "created_at"],
        "properties": {
            "id": {"type": "string", "format": "uuid"},
            "role": {"type": "string", "enum": ["user", "assistant"]},
            "content": {"type": "string"},
            "sources": {"type": "array", "items": ref("Source")},
            "form": SHARED["FormEvent"]["properties"]["form"],
            "action": ref("PendingAction"),
            "request": ref("ServiceRequest"),
            "finish_reason": {"type": "string"},
            "feedback": {"type": ["string", "null"], "enum": ["up", "down", None]},
            "created_at": {"type": "string", "format": "date-time"},
        },
    },
    "Feedback": {"type": "object", "additionalProperties": False, "required": ["rating"],
                 "properties": {"rating": {"type": "string", "enum": ["up", "down"]},
                                "comment": {"type": "string", "maxLength": 1000,
                                            "description": "What was wrong; only kept with rating=down. Not exposed through the admin panel."}}},
    "AnswerMentorQuestion": {"type": "object", "additionalProperties": False, "required": ["answer"],
                             "properties": {"answer": {"type": "string", "minLength": 1, "maxLength": 4000}}},
    "ChecklistItem": {
        "type": "object",
        "required": ["id", "title", "description", "expected_result", "requires_review", "estimated_minutes", "due_at",
                     "position", "status", "completed_at", "returned_for_rework", "rework_comment", "personal",
                     "started"],
        "description": "One task of the intern's checklist as this intern sees it: the teamlead's per-intern edits "
                       "(title, description, expected_result, estimated_minutes, due_at) are already applied and removed "
                       "tasks are not listed.",
        "properties": {
            "id": {"type": "string", "format": "uuid", "description": "Checklist item id (same for all interns for catalog tasks)"},
            "title": {"type": "string"}, "description": {"type": "string"},
            "expected_result": {"type": ["string", "null"]},
            "requires_review": {"type": "boolean"},
            "estimated_minutes": {"type": ["integer", "null"]},
            "due_at": {"type": ["string", "null"], "format": "date-time"},
            "position": {"type": "integer", "description": "Position in this intern's checklist (gaps possible after removals)"},
            "status": {"type": "string", "enum": ["unavailable", "active", "completed", "verified"],
                       "description": "completed + requires_review = waiting for the buddy's review; verified = approved"},
            "completed_at": {"type": ["string", "null"], "format": "date-time"},
            "returned_for_rework": {"type": "boolean",
                                    "description": "The buddy returned (rejected) the latest submission and the intern has not "
                                                   "resubmitted yet. Status is 'active' again: the task belongs in the 'Активно' column."},
            "rework_comment": {"type": ["string", "null"], "description": "The buddy's comment of that return; null when not returned"},
            "personal": {"type": "boolean", "description": "Added for this intern by the teamlead (not from the shared catalog)"},
            "started": {"type": "boolean",
                        "description": "Only for status 'active': the intern took the task into work (POST "
                                       "/api/checklist-items/{itemID}/start). An active task that is not started is "
                                       "available: the web shows it at the top of the 'Задачи' column. Always false "
                                       "for other statuses."},
        },
    },
    "ChecklistStage": {
        "type": "object", "required": ["id", "title", "week_start", "week_end", "goal", "expected_result", "position", "items"],
        "properties": {"id": {"type": "string", "format": "uuid"}, "title": {"type": "string"},
                       "week_start": {"type": "integer"}, "week_end": {"type": "integer"}, "goal": {"type": "string"},
                       "expected_result": {"type": "string"}, "position": {"type": "integer"},
                       "items": {"type": "array", "items": ref("ChecklistItem")}},
    },
    "Checklist": {
        "type": "object",
        "required": ["id", "name", "type", "profession", "stages", "total_items", "completed_items", "completion_percent"],
        "properties": {"id": {"type": "string", "format": "uuid"}, "name": {"type": "string"},
                       "type": {"type": "string", "enum": ["common", "professional"]},
                       "profession": {"type": ["string", "null"], "enum": ["backend", "frontend", "ml", None]},
                       "stages": {"type": "array", "items": ref("ChecklistStage")},
                       "total_items": {"type": "integer"},
                       "completed_items": {"type": "integer", "description": "verified, or completed without review"},
                       "completion_percent": {"type": "number"}},
    },
    "ProgressSummary": {
        "type": "object", "required": ["user_id", "total_items", "completed_items", "completion_percent", "common", "professional"],
        "description": "Both checklists of the intern and the overall counts over both (same for the buddy and the teamlead).",
        "properties": {"user_id": {"type": "string", "format": "uuid"}, "total_items": {"type": "integer"},
                       "completed_items": {"type": "integer"}, "completion_percent": {"type": "number"},
                       "common": ref("Checklist"), "professional": ref("Checklist")},
    },
    "SubmissionHistoryEntry": {
        "type": "object",
        "required": ["id", "progress_id", "attempt_number", "result_text", "result_url", "status", "submitted_at",
                     "reviewed_at", "reviewed_by", "review_comment"],
        "description": "One attempt of a task with its review result; lists are oldest attempt first.",
        "properties": {"id": {"type": "string", "format": "uuid"}, "progress_id": {"type": "string", "format": "uuid"},
                       "attempt_number": {"type": "integer", "minimum": 1},
                       "result_text": {"type": ["string", "null"]}, "result_url": {"type": ["string", "null"]},
                       "status": {"type": "string", "enum": ["pending", "approved", "rejected"]},
                       "submitted_at": {"type": "string", "format": "date-time"},
                       "reviewed_at": {"type": ["string", "null"], "format": "date-time"},
                       "reviewed_by": {"type": ["string", "null"], "format": "uuid", "description": "Reviewer (the buddy) user id"},
                       "review_comment": {"type": ["string", "null"]}},
    },
    "InternTaskPatch": {
        "type": "object", "additionalProperties": False, "minProperties": 1,
        "description": "Teamlead's change of one task for ONE intern. Omitted or null fields keep their current value; "
                       "values cannot be reset to the catalog ones in this version.",
        "properties": {"title": {"type": "string", "minLength": 1, "maxLength": 255},
                       "description": {"type": "string"}, "expected_result": {"type": "string"},
                       "estimated_minutes": {"type": "integer", "minimum": 1},
                       "due_at": {"type": "string", "format": "date-time"},
                       "clear_due_at": {"type": "boolean", "description": "Set true to remove the deadline for this intern, including a catalog deadline. Cannot be combined with a due_at value."}},
    },
    "DemoCompletion": {
        "type": "object", "required": ["intern_id", "items_completed", "submissions_approved"],
        "properties": {"intern_id": {"type": "string", "format": "uuid"},
                       "items_completed": {"type": "integer", "description": "Tasks changed by this call (0 on a repeated call)"},
                       "submissions_approved": {"type": "integer", "description": "Pending submissions approved by this call"}},
    },
    "ChatMetrics": {
        "type": "object", "description": "Independent event counts. Successful generation does not establish resolution.",
        "required": ["questions_total", "answered_by_bot", "chat_errors", "direct_questions", "escalated_to_mentor", "actions_executed"],
        "properties": {
            "questions_total": {"type": "integer", "description": "All user messages, including hints and turns without recorded outcomes."},
            "answered_by_bot": {"type": "integer", "description": "Chat turns with recorded answered completion and non-empty text."},
            "chat_errors": {"type": "integer", "description": "Recorded failed or interrupted chat turns."},
            "direct_questions": {"type": "integer", "description": "Mentor questions without a linked chat proposal."},
            "escalated_to_mentor": {"type": "integer", "description": "Confirmed mentor questions linked to chat proposals."},
            "actions_executed": {"type": "integer"},
        },
    },
}


def stream_events(action_schema, extra=()):
    names = ["StatusEvent", "DeltaEvent", "SourcesEvent", action_schema, "FormEvent", "DoneEvent", "ErrorEvent", *extra]
    return {"oneOf": [ref(n) for n in names]}


def sse(description):
    return {"description": description,
            "content": {"text/event-stream": {"schema": {"type": "string",
                                                          "description": SSE_DESCRIPTION}}}}


BEARER = [{"bearerAuth": []}]
UUID_PARAM = {"name": "id", "in": "path", "required": True, "schema": {"type": "string", "format": "uuid"}}

# Admin panel (teamlead only on the backend; AI endpoints are internal)
INT = {"type": "integer"}
STR = {"type": "string"}
ADMIN_BALANCE = {"type": "object", "required": ["available", "note"], "properties": {
    "available": {"type": "boolean"}, "currency": STR, "usage": {"type": ["number", "null"]},
    "limit": {"type": ["number", "null"]}, "limit_remaining": {"type": ["number", "null"]},
    "usage_daily": {"type": ["number", "null"]}, "usage_weekly": {"type": ["number", "null"]},
    "usage_monthly": {"type": ["number", "null"]}, "is_free_tier": {"type": ["boolean", "null"]},
    "label": {"type": ["string", "null"]}, "note": {**STR, "description": "Human note when no balance is available"}}}
ADMIN_LLM = {"type": "object", "required": ["provider", "mode", "model", "balance"], "properties": {
    "provider": STR, "mode": ref("AiMode"), "model": STR, "fallback_model": STR, "balance": ADMIN_BALANCE,
    "budget": {"type": ["object", "null"], "properties": {
        "daily_units_limit": INT, "daily_units_used": INT,
        "daily_tokens_limit": INT, "daily_tokens_used": INT, "per_minute_limit": INT}}}}
ADMIN_PING = {"type": "object", "required": ["ok", "latency_ms", "answer"], "properties": {
    "ok": {"type": "boolean"}, "mode": ref("AiMode"), "model": STR, "latency_ms": INT, "answer": STR,
    "input_tokens": INT, "output_tokens": INT, "error": STR}}
ADMIN_KB = {"type": "object", "required": ["documents", "chunks"], "properties": {
    "documents": INT, "chunks": INT, "source": STR}}
ADMIN_ACCOUNT = {"type": "object", "required": ["id", "email", "role", "created_at", "active_sessions"], "properties": {
    "id": {"type": "string", "format": "uuid"}, "email": STR, "first_name": STR, "last_name": STR,
    "role": {"type": "string", "enum": ["intern", "buddy", "teamlead"]}, "profession": STR, "team": STR,
    "department": STR, "buddy_name": STR, "teamlead_name": STR,
    "created_at": {"type": "string", "format": "date-time"},
    "last_login_at": {"type": ["string", "null"], "format": "date-time"},
    "active_sessions": {**INT, "description": "Not revoked and not expired sessions"}}}
ADMIN_CHECK = {"type": "object", "required": ["id", "title", "status", "detail", "latency_ms"], "properties": {
    "id": STR, "title": STR, "status": {"type": "string", "enum": ["ok", "error"]}, "detail": STR, "latency_ms": INT}}
ADMIN_SYSTEM = {"type": "object", "required": ["checks", "counters", "hints"], "properties": {
    "checks": {"type": "array", "items": ADMIN_CHECK},
    "counters": {"type": "object", "properties": {
        "users_by_role": {"type": "object", "additionalProperties": INT}, "open_questions": INT,
        "pending_requests": INT, "messages_today": INT, "active_sessions": INT}},
    "hints": {"type": "object", "additionalProperties": INT,
              "description": "task_hints by status (pending, processing, ready) plus unread"}}}
ADMIN_SAMPLE = {"type": "object", "required": ["text"], "properties": {
    "trigger": STR, "text": STR, "detail": STR, "ask": STR}}
ADMIN_NOTIFICATION = {"type": "object", "required": ["id", "title", "source", "when", "cadence", "check", "samples", "live"], "properties": {
    "id": {"type": "string", "enum": ["greeting", "page_hint", "selection", "request_status", "stuck_task",
                                      "mentor_answered", "staff_counts"]},
    "title": STR, "source": {"type": "string", "enum": ["widget", "site", "worker"]}, "when": STR, "cadence": STR,
    "button": STR, "check": {"type": "string", "enum": ["preview", "backend"],
                             "description": "preview: the web shows the sample in the admin's own Бади; backend: POST .../check"},
    "samples": {"type": "array", "items": ADMIN_SAMPLE},
    "live": {"type": "array", "items": {"type": "object", "required": ["label", "value"],
                                         "properties": {"label": STR, "value": INT}}}}}
ADMIN_STUCK_CHECK = {"type": "object", "required": ["overdue_tasks", "pending_before", "ready_before", "pending_after",
                                                    "ready_after", "tasks"], "properties": {
    "overdue_tasks": INT, "pending_before": INT, "ready_before": INT, "pending_after": INT, "ready_after": INT,
    "error": STR, "tasks": {"type": "array", "maxItems": 10, "items": {"type": "object", "properties": {
        "task": STR, "user_email": STR, "hint_status": {"type": "string", "enum": ["none", "pending", "processing", "ready"]},
        "hint_text": {**STR, "maxLength": 200}}}}}}
ADMIN_FORBIDDEN = json_resp("Teamlead only", ERROR)

# ---------------------------------------------------------------- AI spec
ai_spec = {
    "openapi": "3.1.0",
    "info": {"title": "AI-buddy ai (internal)", "version": "0.2.0",
             "description": "Internal API. Called only by Backend inside the Docker network."},
    "servers": [{"url": "http://127.0.0.1:8001"}],
    "paths": {
        "/health": {"get": {"operationId": "health", "responses": {"200": json_resp("Success", {
            "type": "object", "required": ["status", "mode"],
            "properties": {"status": {"type": "string", "enum": ["ok"]}, "mode": ref("AiMode"),
                           "model": {"type": "string"}, "fallback_model": {"type": "string"}}})}}},
        "/chat": {"post": {
            "operationId": "chat", "deprecated": True,
            "description": "Legacy non-streaming chat without user context. Use /v1/chat/stream.",
            "requestBody": json_body(ref("ChatRequest")),
            "responses": {"200": json_resp("Success", ref("ChatResponse")),
                          "422": json_resp("Validation error", {"type": "object"})}}},
        "/v1/chat/stream": {"post": {
            "operationId": "chatStream",
            "description": "Agent turn: retrieval + LLM + optional action proposal. Stateless: Backend sends "
                           "history and verified user context on each call. Event data schemas: "
                           "#/components/schemas/AiStreamEvent (event `action` carries AiActionEvent).",
            "requestBody": json_body(ref("AgentChatRequest")),
            "responses": {"200": sse("Event stream"),
                          "422": json_resp("Validation error", {"type": "object"})}}},
        "/v1/brief/stream": {"post": {
            "operationId": "briefStream",
            "description": "Proactive greeting when the intern opens the chat: stage, active task with a practical "
                           "next step, request status changes, review comments. Same events as chat.",
            "requestBody": json_body(ref("BriefRequest")),
            "responses": {"200": sse("Event stream"), "422": json_resp("Validation error", {"type": "object"})}}},
        "/v1/mentor/draft": {"post": {
            "operationId": "mentorDraft",
            "description": "Draft answer for an escalated question, for the mentor to edit.",
            "requestBody": json_body(ref("MentorDraftRequest")),
            "responses": {"200": json_resp("Draft", ref("MentorDraft")),
                          "429": json_resp("Generation budget unavailable", ERROR),
                "502": json_resp("LLM unavailable", ERROR)}}},
        "/v1/analytics/gaps": {"post": {
            "operationId": "knowledgeGaps",
            "description": "Group escalated / unanswered questions by topic.",
            "requestBody": json_body(ref("GapsRequest")),
            "responses": {"200": json_resp("Report", ref("GapsReport"))}}},
        "/hint": {"post": {
            "operationId": "taskHint",
            "description": "Internal on-demand hint. Task timers only offer help locally.",
            "requestBody": json_body({"type": "object", "required": ["title"], "properties": {
                "title": {"type": "string", "minLength": 1, "maxLength": 300},
                "description": {"type": ["string", "null"], "maxLength": 4000},
                "expected_result": {"type": ["string", "null"], "maxLength": 2000},
                "estimated_minutes": {"type": ["integer", "null"], "minimum": 1}}}),
            "responses": {"200": json_resp("Hint", {"type": "object", "required": ["hint"], "properties": {
                "hint": {"type": "string"},
                "sources": {"type": "array", "items": {"type": "string"}, "description": "KB document titles named in the hint"}}}),
                "429": json_resp("Generation budget unavailable", ERROR),
                "502": json_resp("LLM unavailable", ERROR)}}},
        "/v1/kb/lint": {"get": {
            "operationId": "kbLint",
            "description": "Contradictions and stale documents in the knowledge base (cached; refreshed on reload).",
            "responses": {"200": json_resp("Report", ref("KbLintReport"))}}},
        "/v1/kb/docs/{doc_id}": {"get": {
            "operationId": "kbDocument",
            "parameters": [{"name": "doc_id", "in": "path", "required": True, "schema": {"type": "string"}}],
            "description": "One KB document (all sections) by the source id from chat events.",
            "responses": {"200": json_resp("Document", ref("KbDocument")), "404": json_resp("No such document", ERROR)}}},
        "/v1/suggestions": {"get": {
            "operationId": "suggestions",
            "description": "Ready-made questions (data/suggestions.json) whose document section exists in the current index, "
                           "each with a short excerpt of that section.",
            "responses": {"200": json_resp("Suggestions", {"type": "object", "required": ["suggestions"], "properties": {
                "suggestions": {"type": "array", "items": {"type": "object"}}}})}}},
        "/v1/kb/reload": {"post": {
            "operationId": "kbReload",
            "description": "Re-read the knowledge base from its source (Markdown dir or Confluence) and re-index.",
            "responses": {"200": json_resp("Reloaded", {
                "type": "object", "required": ["documents", "chunks"],
                "properties": {"documents": {"type": "integer"}, "chunks": {"type": "integer"},
                               "source": {"type": "string"}}}),
                          "502": json_resp("Source unavailable or empty; the previous index is kept", ERROR)}}},
        "/v1/admin/llm": {"get": {
            "operationId": "adminLlm",
            "description": "Provider, model, mode and API balance for the admin panel. OpenRouter: GET {base}/key; other "
                           "providers return a note. Never contains the key or a raw provider error.",
            "responses": {"200": json_resp("Status", ADMIN_LLM)}}},
        "/v1/admin/llm-ping": {"post": {
            "operationId": "adminLlmPing",
            "description": "Tiny completion (max_tokens 16) with the same base URL, key, model and extra body as chat; "
                           "canned result in mock mode. Failures are reported in the body (ok=false).",
            "responses": {"200": json_resp("Ping result", ADMIN_PING)}}},
        "/v1/admin/kb": {"get": {
            "operationId": "adminKb", "description": "Document and chunk counts of the current index.",
            "responses": {"200": json_resp("Counts", ADMIN_KB)}}},
        "/metrics": {"get": {
            "operationId": "metrics", "description": "Prometheus metrics (latency, tokens, finish reasons, errors).",
            "responses": {"200": {"description": "Prometheus text format",
                                  "content": {"text/plain": {"schema": {"type": "string"}}}}}}},
    },
    "components": {"schemas": {**deepcopy(SHARED), **deepcopy(AI_ONLY),
                               "AiStreamEvent": stream_events("AiActionEvent")}},
}

# ---------------------------------------------------------------- Backend spec
old_backend = json.loads((ROOT / "backend.openapi.json").read_text(encoding="utf-8"))
# Keep every path the backend team owns (auth, checklists, calendar, notes, ...); only the AI paths below are generated.
backend_paths = dict(old_backend["paths"])
backend_paths.update({
    "/api/chat": {"post": {
        "operationId": "chat", "deprecated": True, "security": BEARER,
        "description": "Legacy non-streaming chat. Use /api/chat/stream.",
        "requestBody": json_body(ref("ChatRequest")),
        "responses": {"200": json_resp("Success", ref("ChatResponse")),
                      "400": json_resp("Invalid request", ERROR), "401": json_resp("Unauthorized", ERROR),
                      "502": json_resp("AI unavailable", ERROR)}}},
    "/api/chat/stream": {"post": {
        "operationId": "chatStream", "security": BEARER,
        "description": "Streams the assistant answer. Backend: validates input, loads/creates conversation, "
                       "builds verified UserContext, calls AI /v1/chat/stream, re-emits events, persists both "
                       "messages, and converts the AI `action` (ActionProposal) into a stored PendingAction "
                       "emitted as `action` (BackendActionEvent). First event is `meta`. A failed write emits error instead of action or done. Event data schemas: "
                       "#/components/schemas/BackendStreamEvent.",
        "requestBody": json_body(ref("StreamChatRequest")),
        "responses": {"200": sse("Event stream"), "400": json_resp("Invalid request", ERROR),
                      "401": json_resp("Unauthorized", ERROR), "404": json_resp("Conversation not found", ERROR)}}},
    "/api/chat/messages": {"get": {
        "operationId": "chatMessages", "security": BEARER,
        "description": "Messages of a conversation (default: the user's latest), oldest first.",
        "parameters": [{"name": "conversation_id", "in": "query", "required": False,
                        "schema": {"type": "string", "format": "uuid"}}],
        "responses": {"200": json_resp("Success", {
            "type": "object", "required": ["conversation_id", "messages"],
            "properties": {"conversation_id": {"type": ["string", "null"]},
                           "messages": {"type": "array", "items": ref("ChatMessage")}}}),
            "401": json_resp("Unauthorized", ERROR)}}},
    "/api/chat/messages/{id}/feedback": {"post": {
        "operationId": "chatFeedback", "security": BEARER, "parameters": [UUID_PARAM],
        "requestBody": json_body(ref("Feedback")),
        "responses": {"204": {"description": "Saved"}, "404": json_resp("Not found", ERROR)}}},
    "/api/actions/{id}/confirm": {"post": {
        "operationId": "confirmAction", "security": BEARER, "parameters": [UUID_PARAM],
        "description": "Idempotent. Re-checks RBAC and params, executes once via the mock corporate service "
                       "adapter. A retry returns the original number with the current decision and comment.",
        "responses": {"200": json_resp("Executed (or already executed)", ref("ActionResult")),
                      "403": json_resp("No assigned recipient", ERROR),
                      "404": json_resp("Not found / not owner", ERROR),
                      "409": json_resp("Action cancelled", ERROR),
                      "422": json_resp("Invalid params", ERROR)}}},
    "/api/actions/{id}/cancel": {"post": {
        "operationId": "cancelAction", "security": BEARER, "parameters": [UUID_PARAM],
        "responses": {"200": json_resp("Cancelled", ref("PendingAction")),
                      "404": json_resp("Not found", ERROR), "409": json_resp("Already executed", ERROR)}}},
    "/api/suggestions": {"get": {
        "operationId": "chatSuggestions", "security": BEARER,
        "description": "Ready-made questions the chat shows as the placeholder of the empty input (AI /v1/suggestions). "
                       "Only entries whose document section exists in the knowledge base are returned.",
        "responses": {"200": json_resp("Suggestions", {"type": "object", "required": ["suggestions"], "properties": {
            "suggestions": {"type": "array", "items": {"type": "object", "required": ["question", "doc_id", "title", "heading", "url", "excerpt"], "properties": {
                "question": {"type": "string"}, "doc_id": {"type": "string"}, "title": {"type": "string"},
                "heading": {"type": "string"}, "url": {"type": "string"}, "excerpt": {"type": "string"}}}}}})}}},
    "/api/chat/hint": {"post": {
        "operationId": "chatHint", "security": BEARER,
        "description": "Answers one of the suggestions WITHOUT the model: a short excerpt of the document section plus a link. "
                       "The text is built by the backend from the knowledge base (the client sends only the question). Both messages "
                       "join the conversation, so the user's next message goes through the model with this exchange as history.",
        "requestBody": json_body({"type": "object", "required": ["question"], "properties": {
            "question": {"type": "string"}, "conversation_id": {"type": ["string", "null"], "format": "uuid"}}}),
        "responses": {"200": json_resp("Hint", {"type": "object", "required": ["conversation_id", "message_id", "text", "sources"], "properties": {
            "conversation_id": {"type": "string", "format": "uuid"}, "message_id": {"type": "string", "format": "uuid"},
            "text": {"type": "string"}, "sources": {"type": "array", "items": ref("Source")}}}),
                      "404": json_resp("Not one of the suggestions", ERROR)}}},
    "/api/auth/link": {"post": {
        "operationId": "linkSession",
        "description": "Opens a NEW session of the same user for another client (the Chrome extension next to the web app), "
                       "without the password: the caller proves possession of its own refresh token, which is not rotated. "
                       "Each client keeps its own refresh-token chain (rotation + replay detection would revoke a shared one). "
                       "Logging one client out does not sign the other out.",
        "requestBody": json_body({"type": "object", "required": ["refresh_token"], "properties": {"refresh_token": {"type": "string"}}}),
        "responses": {"201": json_resp("New session", {"type": "object", "required": ["access_token", "refresh_token", "expires_in"], "properties": {
            "access_token": {"type": "string"}, "refresh_token": {"type": "string"}, "token_type": {"type": "string"},
            "expires_in": {"type": "integer"}}}),
                      "401": json_resp("Invalid, expired, revoked or already rotated refresh token", ERROR)}}},
    "/api/requests": {"get": {
        "operationId": "listRequests", "security": BEARER,
        "description": "Current user's requests in corporate services (mock), newest first.",
        "responses": {"200": json_resp("Success", {"type": "array", "items": ref("ServiceRequest")})}},
        "post": {
            "operationId": "createRequest", "security": BEARER,
            "description": "Create a leave or access request from the form in the chat window. Submitting the form is the "
                           "user's explicit confirmation; validation and policy are the same as for a confirmed chat action "
                           "(e.g. interns never get admin access: 422).",
            "requestBody": json_body({"type": "object", "required": ["type", "params"], "properties": {
                "type": {"type": "string", "enum": ["leave_request", "access_request"]},
                "idempotency_key": {"type": "string", "minLength": 8, "maxLength": 128,
                                    # Unicode White_Space, matching Go unicode.IsSpace.
                                    "not": {"pattern": r"[\u0009-\u000d\u0020\u0085\u00a0\u1680\u2000-\u200a\u2028\u2029\u202f\u205f\u3000]"},
                                    "description": "Use a fresh key per form. Retry unchanged data with the same key. Legacy clients without keys create a new request each time."},
                "params": {"type": "object", "additionalProperties": {"type": "string"},
                           "description": "leave_request: kind (day_off|vacation), date_from, date_to, comment?; "
                                          "access_request: system, resource, access_level (read|write), justification"}}}),
            "responses": {"201": json_resp("Created", ref("ServiceRequest")),
                          "200": json_resp("Existing request and current status", ref("ServiceRequest")),
                          "403": json_resp("No assigned team lead", ERROR),
                          "409": json_resp("Key already used for different data", ERROR),
                          "422": json_resp("Invalid params or not allowed by policy", ERROR)}}},
    "/api/requests/{id}": {"get": {
        "operationId": "getRequest", "security": BEARER, "parameters": [UUID_PARAM],
        "responses": {"200": json_resp("Success", ref("ServiceRequest")), "404": json_resp("Not found", ERROR)}}},
    "/api/buddy/questions": {"get": {
        "operationId": "buddyQuestions", "security": BEARER,
        "description": "Buddy only (not the teamlead): questions escalated by the buddy's interns.",
        "parameters": [{"name": "status", "in": "query", "required": False,
                        "schema": {"type": "string", "enum": ["open", "answered"]}}],
        "responses": {"200": json_resp("Success", {"type": "array", "items": ref("MentorQuestion")}),
                      "403": json_resp("Not a buddy", ERROR)}}},
    "/api/buddy/questions/{id}/answer": {"post": {
        "operationId": "answerQuestion", "security": BEARER, "parameters": [UUID_PARAM],
        "requestBody": json_body(ref("AnswerMentorQuestion")),
        "responses": {"200": json_resp("Answered", ref("MentorQuestion")),
                      "403": json_resp("Not this buddy's intern", ERROR)}}},
    "/api/chat/brief/stream": {"post": {
        "operationId": "chatBrief", "security": BEARER,
        "description": "Proactive brief when the intern opens the chat (call at most once per session/day). "
                       "Backend builds UserContext, calls AI /v1/brief/stream and re-emits events like /api/chat/stream.",
        "responses": {"200": sse("Event stream"), "401": json_resp("Unauthorized", ERROR)}}},
    "/api/buddy/questions/{id}/draft": {"get": {
        "operationId": "questionDraft", "security": BEARER, "parameters": [UUID_PARAM],
        "description": "Only the currently assigned recipient can request a draft.",
        "responses": {"429": json_resp("Generation limit reached", ERROR),
                      "404": json_resp("Question unavailable", ERROR), "200": json_resp("Draft", ref("MentorDraft")), "403": json_resp("Not this buddy's intern", ERROR),
                      "502": json_resp("AI unavailable", ERROR)}}},
    "/api/admin/kb/gaps": {"get": {
        "operationId": "adminKbGaps", "security": BEARER,
        "description": "Personal questions are private. Returns an empty report with unavailable_reason=private_questions.",
        "responses": {"200": json_resp("Report", ref("GapsReport")), "403": json_resp("Forbidden", ERROR)}}},
    "/api/admin/kb/lint": {"get": {
        "operationId": "adminKbLint", "security": BEARER,
        "description": "Admin panel: knowledge-base contradictions and stale documents (AI /v1/kb/lint). Moved from /api/kb/lint.",
        "responses": {"200": json_resp("Report", ref("KbLintReport")), "403": json_resp("Forbidden", ERROR)}}},
    "/api/kb/docs/{id}": {"get": {
        "operationId": "kbDocument", "security": BEARER,
        "parameters": [{"name": "id", "in": "path", "required": True, "schema": {"type": "string", "pattern": "^[A-Za-z0-9_.-]{1,128}$"}}],
        "description": "Any signed-in user: one knowledge-base document by the source id from chat events (published local Markdown or AI /v1/kb/docs/{doc_id} for remote sources). "
                       "Opened in the chat when the user clicks a source.",
        "responses": {"200": json_resp("Document", ref("KbDocument")), "404": json_resp("No such document", ERROR),
                      "502": json_resp("AI unavailable", ERROR)}}},
    "/api/questions/{id}/redirect": {"post": {
        "operationId": "redirectQuestion", "security": BEARER, "parameters": [UUID_PARAM],
        "description": "Intern confirms sending an open question and its context to the previewed current buddy.",
        "requestBody": json_body({"type": "object", "required": ["buddy_id"], "additionalProperties": False,
                                   "properties": {"buddy_id": {"type": "string", "format": "uuid"}}}),
        "responses": {"200": json_resp("Transferred", {"type": "object", "required": ["ok"],
                                                        "properties": {"ok": {"type": "boolean"}}}),
                      "400": json_resp("Invalid request", ERROR), "401": json_resp("Unauthorized", ERROR),
                      "403": json_resp("Only interns may transfer their own questions", ERROR),
                      "409": json_resp("Question or assignment changed. Refresh and confirm again.", ERROR)}}},
    "/api/questions": {"get": {
        "operationId": "ownQuestions", "security": BEARER,
        "description": "The intern's own questions escalated to the buddy, newest first (to notify about answers; "
                       "the answer is also added to the chat conversation the question came from).",
        "responses": {"200": json_resp("Success", {"type": "array", "items": ref("MentorQuestion")})}},
        "post": {
            "operationId": "createQuestion", "security": BEARER,
            "description": "Ask the buddy a question directly (the \"Вопросы наставнику\" tab), without the chat. "
                           "Same storage as a confirmed mentor_question action; the buddy sees it in the mentor desk.",
            "requestBody": json_body({"type": "object", "required": ["question"], "properties": {
                "question": {"type": "string", "minLength": 1, "maxLength": 2000}}}),
            "responses": {"201": json_resp("Created", ref("MentorQuestion")),
                          "403": json_resp("No assigned mentor", ERROR),
                          "422": json_resp("Empty question", ERROR)}}},
    "/api/buddy/requests": {"get": {
        "operationId": "staffRequests", "security": BEARER,
        "description": "Teamlead only. By default all pending requests and the latest 100 decisions. Pagination applies only to history.",
        "parameters": [
            {"name": "status", "in": "query", "schema": {"type": "string", "enum": ["pending_approval", "history"]}},
            {"name": "limit", "in": "query", "schema": {"type": "integer", "minimum": 1, "maximum": 100, "default": 100}},
            {"name": "offset", "in": "query", "schema": {"type": "integer", "minimum": 0, "default": 0}},
        ],
        "responses": {"200": json_resp("Success", {"type": "array", "items": {
            "type": "object", "required": ["request", "intern_id", "intern_name"],
            "properties": {"request": ref("ServiceRequest"), "intern_id": {"type": "string", "format": "uuid"},
                           "intern_name": {"type": "string"}}}}),
            "400": json_resp("Invalid filter or pagination", ERROR),
            "403": json_resp("Not a teamlead", ERROR)}}},
    "/api/buddy/requests/{id}/decision": {"post": {
        "operationId": "decideRequest", "security": BEARER, "parameters": [UUID_PARAM],
        "description": "Mock corporate approval: only the intern's teamlead approves or rejects a pending request, with a comment. "
                       "The intern sees the new status in /api/requests, the brief and the extension.",
        "requestBody": json_body({"type": "object", "required": ["status"], "properties": {
            "status": {"type": "string", "enum": ["approved", "rejected"]},
            "comment": {"type": "string", "maxLength": 500}}}),
        "responses": {"200": json_resp("Decided", ref("ServiceRequest")), "400": json_resp("Invalid status", ERROR),
                      "403": json_resp("Not a teamlead", ERROR),
                      "404": json_resp("Not found / not this staff's intern", ERROR),
                      "409": json_resp("Already decided", ERROR)}}},
    "/api/admin/accounts": {"get": {
        "operationId": "adminAccounts", "security": BEARER,
        "description": "Teamlead only: currently assigned team accounts with role, profession, team, buddy/teamlead names, last login and the "
                       "number of active sessions. Never returns password hashes, tokens or secrets.",
        "responses": {"200": json_resp("Accounts", {"type": "object", "required": ["accounts"], "properties": {
            "accounts": {"type": "array", "items": ADMIN_ACCOUNT}}}), "403": ADMIN_FORBIDDEN}}},
    "/api/admin/accounts/{userID}/onboarding": {"post": {
        "operationId": "adminRestartOnboarding", "security": BEARER,
        "description": "Admin only: start the onboarding tour again for an intern. Clears last_login_at, so the next login "
                       "reports is_first_login=true and the web app shows the welcome tour. Staff accounts: 404.",
        "parameters": [{"name": "userID", "in": "path", "required": True, "schema": {"type": "string", "format": "uuid"}}],
        "responses": {"204": {"description": "Onboarding will start at the next login"},
                      "400": json_resp("Invalid user ID", ERROR), "403": ADMIN_FORBIDDEN,
                      "404": json_resp("No such intern", ERROR)}}},
    "/api/admin/access": {"get": {
        "operationId": "adminAccess", "security": BEARER,
        "description": "Any signed-in user: is the admin panel open for this role (teamlead only).",
        "responses": {"200": json_resp("Access", {"type": "object", "required": ["allowed"], "properties": {"allowed": {"type": "boolean"}}})}}},
    "/api/admin/feedback": {"get": {
        "operationId": "adminFeedback", "security": BEARER,
        "description": "Team feedback counts only. The legacy items array is empty.",
        "responses": {"200": json_resp("Feedback", {"type": "object", "required": ["up", "down", "items"], "properties": {
            "up": {"type": "integer"}, "down": {"type": "integer"},
            "items": {"type": "array", "items": {"type": "object", "properties": {
                "message_id": {"type": "string"}, "comment": {"type": "string"}, "created_at": {"type": "string", "format": "date-time"}}}}}}),
            "403": json_resp("Forbidden", ERROR)}}},
    "/api/admin/llm": {"get": {
        "operationId": "adminLlm", "security": BEARER,
        "description": "Teamlead only: provider, model, mode and API balance (AI /v1/admin/llm).",
        "responses": {"200": json_resp("Status", ADMIN_LLM), "403": ADMIN_FORBIDDEN,
                      "502": json_resp("AI unavailable", ERROR)}}},
    "/api/admin/llm/ping": {"post": {
        "operationId": "adminLlmPing", "security": BEARER,
        "description": "Teamlead only: a tiny completion to check the model (AI /v1/admin/llm-ping).",
        "responses": {"200": json_resp("Ping result", ADMIN_PING), "403": ADMIN_FORBIDDEN,
                      "502": json_resp("AI unavailable", ERROR)}}},
    "/api/admin/system": {"get": {
        "operationId": "adminSystem", "security": BEARER,
        "description": "Teamlead only: health checks (database, AI service, knowledge base, hint worker) and counters.",
        "responses": {"200": json_resp("Status", ADMIN_SYSTEM), "403": ADMIN_FORBIDDEN}}},
    "/api/admin/kb/reload": {"post": {
        "operationId": "adminKbReload", "security": BEARER,
        "description": "Teamlead only: re-read the knowledge base (AI /v1/kb/reload).",
        "responses": {"200": json_resp("Reloaded", ADMIN_KB), "403": ADMIN_FORBIDDEN,
                      "502": json_resp("AI unavailable", ERROR)}}},
    "/api/admin/notifications": {"get": {
        "operationId": "adminNotifications", "security": BEARER,
        "description": "Teamlead only: catalog of Бади's pop-up notifications (single source of truth) with live numbers "
                       "for backend-backed entries.",
        "responses": {"200": json_resp("Catalog", {"type": "object", "required": ["items"], "properties": {
            "items": {"type": "array", "items": ADMIN_NOTIFICATION}}}), "403": ADMIN_FORBIDDEN}}},
    "/api/admin/notifications/stuck_task/check": {"post": {
        "operationId": "adminCheckStuckTask", "security": BEARER,
        "description": "Teamlead only: create local help offers for assigned interns and report overdue tasks, hints before/after "
                       "and up to 10 affected tasks.",
        "responses": {"200": json_resp("Result", ADMIN_STUCK_CHECK), "403": ADMIN_FORBIDDEN}}},
    "/api/checklist-items/{itemID}/comments": {
        "get": {
            "operationId": "listTaskComments", "security": BEARER,
            "description": "Thread of comments under one task of one intern, oldest first. An intern sees their own thread "
                           "(intern_id omitted); a buddy or teamlead must pass intern_id of their own intern.",
            "parameters": [{"name": "itemID", "in": "path", "required": True, "schema": {"type": "string", "format": "uuid"}},
                           {"name": "intern_id", "in": "query", "required": False, "schema": {"type": "string", "format": "uuid"}}],
            "responses": {"200": json_resp("Comments", {"type": "array", "items": ref("TaskComment")}),
                          "400": json_resp("intern_id missing for staff / invalid", ERROR),
                          "403": json_resp("Not the owner, nor their buddy / teamlead", ERROR),
                          "404": json_resp("The task is not in that intern's checklists", ERROR)}},
        "post": {
            "operationId": "addTaskComment", "security": BEARER,
            "description": "Add a comment (text and/or up to 5 files, each <= 5 MiB, <= 10 MiB in total; images, PDF, text, CSV, "
                           "JSON, ZIP, Office documents). author_role is the caller's role. Same access rules as GET.",
            "parameters": [{"name": "itemID", "in": "path", "required": True, "schema": {"type": "string", "format": "uuid"}}],
            "requestBody": {"required": True, "content": {"multipart/form-data": {"schema": {
                "type": "object", "properties": {
                    "body": {"type": "string", "maxLength": 2000},
                    "intern_id": {"type": "string", "format": "uuid", "description": "Staff only"},
                    "files": {"type": "array", "maxItems": 5, "items": {"type": "string", "format": "binary"}}}}}}},
            "responses": {"201": json_resp("Created", ref("TaskComment")),
                          "400": json_resp("Empty comment, wrong file type or too many files", ERROR),
                          "403": json_resp("Not the owner, nor their buddy / teamlead", ERROR),
                          "404": json_resp("The task is not in that intern's checklists", ERROR),
                          "413": json_resp("Attachments too large", ERROR)}}},
    "/api/attachments/{attachmentID}": {"get": {
        "operationId": "downloadAttachment", "security": BEARER,
        "description": "File of a comment. Images are served inline, everything else as a download; "
                       "always nosniff and CSP sandbox. Owner intern, their buddy and teamlead only.",
        "parameters": [{"name": "attachmentID", "in": "path", "required": True, "schema": {"type": "string", "format": "uuid"}}],
        "responses": {"200": {"description": "File bytes", "content": {"application/octet-stream": {
            "schema": {"type": "string", "format": "binary"}}}},
            "403": json_resp("Forbidden", ERROR), "404": json_resp("Not found", ERROR)}}},
    "/api/metrics/chat": {"get": {
        "operationId": "chatMetrics", "security": BEARER,
        "description": "Buddy or team lead: aggregated assistant metrics for own interns.",
        "responses": {"200": json_resp("Success", ref("ChatMetrics"))}}},
})

# ---- checklists: typed responses and per-intern edits (backend-owned paths, extended in place; idempotent)
INTERN_PARAM = {"name": "internID", "in": "path", "required": True, "schema": {"type": "string", "format": "uuid"}}
ITEM_PARAM = {"name": "itemID", "in": "path", "required": True, "schema": {"type": "string", "format": "uuid"}}
backend_paths["/api/checklists"]["get"].update({
    "security": BEARER,
    "description": "Intern only: the intern's common and professional checklists with progress. Items carry "
                   "returned_for_rework / rework_comment (task returned by the buddy) and personal.",
    "responses": {"200": json_resp("Intern's common and professional checklists", {
        "type": "object", "required": ["common", "professional"],
        "properties": {"common": ref("Checklist"), "professional": ref("Checklist")}}),
        "403": json_resp("Not an intern", ERROR)}})
backend_paths["/api/progress"]["get"].update({
    "security": BEARER,
    "responses": {"200": json_resp("Progress", ref("ProgressSummary")), "403": json_resp("Not an intern", ERROR)}})
backend_paths["/api/staff/interns/{internID}/progress"]["get"].update({
    "security": BEARER,
    "description": "Assigned buddy or assigned teamlead: both checklists (common and professional) of the intern and the "
                   "overall counts over both. Items carry returned_for_rework, rework_comment and personal.",
    "responses": {"200": json_resp("Progress", ref("ProgressSummary")), "403": json_resp("Not buddy or teamlead", ERROR),
                  "404": json_resp("Intern not assigned", ERROR)}})
backend_paths["/api/checklist-items/{itemID}/submissions"]["get"].update({
    "security": BEARER,
    "description": "Intern only: own submission history of the task, oldest attempt first.",
    "responses": {"200": json_resp("Submission history", {"type": "array", "items": ref("SubmissionHistoryEntry")})}})
review_op = backend_paths["/api/buddy/submissions/{submissionID}/review"]["post"]
review_op["description"] = (
    "Buddy only: approve or return a submission of the buddy's intern. A teamlead gets 403 (teamleads read the history "
    "via GET /api/staff/interns/{internID}/checklist-items/{itemID}/submissions but never review).")
review_op.setdefault("responses", {})["403"] = json_resp("Not a buddy (teamleads cannot review)", ERROR)
create_task = backend_paths["/api/teamlead/interns/{internID}/checklist-items"]["post"]
create_task["description"] = (
    "Assigned teamlead inserts a personal item for THIS intern at a 1-based position of the common or professional "
    "checklist (checklist_type, default professional). The checklist response includes nullable due_at; existing "
    "completed and active statuses are preserved.")
create_task["requestBody"]["content"]["application/json"]["schema"]["properties"]["checklist_type"] = {
    "type": "string", "enum": ["common", "professional"], "default": "professional"}
create_task["responses"]["201"] = json_resp("Personal task ID", {
    "type": "object", "required": ["id"], "properties": {"id": {"type": "string", "format": "uuid"}}})
backend_paths.update({
    "/api/checklist-items/{itemID}/start": {"post": {
        "operationId": "startChecklistItem", "security": BEARER, "parameters": [ITEM_PARAM],
        "description": "Intern only: take an available task into work (the board moves it from 'Задачи' to 'Активно'). "
                       "Completing or submitting a task makes the next catalog task available (status 'active', "
                       "started=false), not started. Idempotent for a started task.",
        "responses": {"204": {"description": "Started (or already started)"},
                      "400": json_resp("Invalid item ID", ERROR), "401": json_resp("Unauthorized", ERROR),
                      "403": json_resp("Not an intern", ERROR),
                      "404": json_resp("Task is not in the intern's checklists", ERROR),
                      "409": json_resp("Task is locked or finished, or belongs to the previous profession track", ERROR)}}},
    "/api/staff/interns/{internID}/checklist-items/{itemID}/submissions": {"get": {
        "operationId": "getInternSubmissionHistory", "security": BEARER, "parameters": [INTERN_PARAM, ITEM_PARAM],
        "description": "Read-only review history of one task of an intern, oldest attempt first: the intern's buddy or the "
                       "intern's teamlead. Works for tasks the teamlead removed too.",
        "responses": {"200": json_resp("Submission history", {"type": "array", "items": ref("SubmissionHistoryEntry")}),
                      "400": json_resp("Invalid ID", ERROR), "403": json_resp("Not buddy or teamlead", ERROR),
                      "404": json_resp("Intern not assigned to the caller, or the task is not in the intern's checklists", ERROR)}}},
    "/api/teamlead/interns/{internID}/checklist-items/{itemID}": {
        "patch": {
            "operationId": "updateInternTask", "security": BEARER, "parameters": [INTERN_PARAM, ITEM_PARAM],
            "description": "Assigned teamlead changes a task (catalog or personal) for THIS intern only: stored as per-intern "
                           "overrides, the shared catalog and other interns are not changed. Status and review flag are not editable.",
            "requestBody": json_body(ref("InternTaskPatch")),
            "responses": {"204": {"description": "Updated"},
                          "400": json_resp("Invalid ID, empty patch, empty title, estimate < 1 or invalid due_at", ERROR),
                          "403": json_resp("Not teamlead", ERROR),
                          "404": json_resp("Intern not assigned, or the task is not in (or was removed from) the intern's checklists", ERROR),
                          "409": json_resp("Task belongs to the intern's previous profession track", ERROR)}},
        "delete": {
            "operationId": "removeInternTask", "security": BEARER, "parameters": [INTERN_PARAM, ITEM_PARAM],
            "description": "Assigned teamlead removes a task from THIS intern's checklist (soft delete; idempotent). The task "
                           "disappears from /api/checklists and progress counts; its submissions and comments are kept. If it "
                           "was the intern's current catalog task, the next one becomes active.",
            "responses": {"204": {"description": "Removed (or already removed)"},
                          "400": json_resp("Invalid ID", ERROR), "403": json_resp("Not teamlead", ERROR),
                          "404": json_resp("Intern not assigned, or the task is not in the intern's checklists", ERROR),
                          "409": json_resp("Task belongs to the intern's previous profession track", ERROR)}}},
    "/api/admin/accounts/{userID}/complete-checklists": {"post": {
        "operationId": "adminCompleteChecklists", "security": BEARER,
        "parameters": [{"name": "userID", "in": "path", "required": True, "schema": {"type": "string", "format": "uuid"}}],
        "description": "DEMO ONLY (admin panel): mark every task of the intern's current checklists done so both reach 100% "
                       "and the web app offers the checklist feedback form. Review tasks become verified and pending "
                       "submissions are approved on behalf of the intern's buddy (comment 'Демо: ...'). Idempotent. Guarded "
                       "by current assignment to this team lead.",
        "responses": {"200": json_resp("Done", ref("DemoCompletion")), "400": json_resp("Invalid user ID", ERROR),
                      "401": json_resp("Unauthorized", ERROR), "403": ADMIN_FORBIDDEN,
                      "404": json_resp("No such intern", ERROR)}}},
})

backend_spec = {
    "openapi": "3.1.0",
    "info": {"title": "AI-buddy backend (public)", "version": "0.2.0",
             "description": "Backend-owned paths are kept as they are in this file; AI/chat paths are generated by "
                            "contracts/build_contracts.py."},
    "servers": old_backend.get("servers", [{"url": "http://127.0.0.1:8080"}]),
    "paths": backend_paths,
    "components": {
        "securitySchemes": {"bearerAuth": {"type": "http", "scheme": "bearer", "bearerFormat": "JWT"}},
        "schemas": {**deepcopy(SHARED), **deepcopy(BACKEND_ONLY),
                    "BackendStreamEvent": stream_events("BackendActionEvent", extra=("MetaEvent",))},
    },
}

for name, spec in (("ai", ai_spec), ("backend", backend_spec)):
    (ROOT / f"{name}.openapi.json").write_text(json.dumps(spec, ensure_ascii=False, indent=2) + "\n",
                                               encoding="utf-8", newline="\n")
print("contracts written")
