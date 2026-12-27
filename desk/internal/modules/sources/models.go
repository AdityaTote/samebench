package sources

import (
	"desk/internal/lib/s3"

	"github.com/google/uuid"
)

type ReserveUploadRequest struct {
	Filename       string `json:"filename"`
	MimeType       string `json:"mime_type"`
	SizeBytes      int64  `json:"size_bytes"`
	ChecksumSHA256 string `json:"checksum_sha256"`
}

type AddSourceRequest struct {
	InputKind string  `json:"input_kind"`
	URL       *string `json:"url"`
	Text      *string `json:"text"`
	Title     *string `json:"title"`
}

type ReplaceVersionRequest struct {
	InputKind      string  `json:"input_kind"`
	Filename       *string `json:"filename"`
	MimeType       *string `json:"mime_type"`
	SizeBytes      *int64  `json:"size_bytes"`
	ChecksumSHA256 *string `json:"checksum_sha256"`
	URL            *string `json:"url"`
	Text           *string `json:"text"`
	Title          *string `json:"title"`
}

type RenameSourceRequest struct {
	Title string `json:"title"`
}

type UploadReservedResponse struct {
	SourceID     uuid.UUID           `json:"source_id"`
	Version      int32               `json:"version"`
	TargetStatus string              `json:"target_status"`
	Upload       *s3.PresignedUpload `json:"upload"`
}

type SourceQueuedResponse struct {
	SourceID     uuid.UUID `json:"source_id"`
	Version      int32     `json:"version"`
	JobID        uuid.UUID `json:"job_id"`
	TargetStatus string    `json:"target_status"`
}

type SourceCatalogResponse struct {
	WorkspaceID        uuid.UUID `json:"workspace_id"`
	SourceID           uuid.UUID `json:"source_id"`
	Title              string    `json:"title"`
	InputKind          string    `json:"input_kind"`
	ContentType        *string   `json:"content_type"`
	TargetVersion      int32     `json:"target_version"`
	TargetStatus       string    `json:"target_status"`
	ActiveVersion      *int32    `json:"active_version"`
	IsSearchable       bool      `json:"is_searchable"`
	LatestIsSearchable bool      `json:"latest_is_searchable"`
	Stage              *string   `json:"stage"`
	JobStatus          *string   `json:"job_status"`
	ErrorCode          *string   `json:"error_code"`
}

type sourceIdempotencyRef struct {
	SourceID uuid.UUID `json:"source_id"`
	Version  int32     `json:"version"`
	JobID    uuid.UUID `json:"job_id,omitempty"`
}

type ingestionEventPayload struct {
	Type        string    `json:"type"`
	EventID     uuid.UUID `json:"event_id"`
	JobID       uuid.UUID `json:"job_id"`
	WorkspaceID uuid.UUID `json:"workspace_id"`
	SourceID    uuid.UUID `json:"source_id"`
	Version     int32     `json:"version"`
	Attempt     int       `json:"attempt"`
	OccurredAt  string    `json:"occurred_at"`
	TraceID     string    `json:"trace_id"`
}
