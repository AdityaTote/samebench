package results

import (
	"encoding/json"

	"github.com/google/uuid"
)

type PostCallTasks struct {
	ArchiveTranscript     string `json:"archive_transcript"`
	ConversationSynthesis string `json:"conversation_synthesis"`
	LearningAnalysis      string `json:"learning_analysis"`
}

type PostCallResponse struct {
	SessionID uuid.UUID     `json:"session_id"`
	Status    string        `json:"status"`
	Tasks     PostCallTasks `json:"tasks"`
}

type TranscriptTurnResponse struct {
	SequenceNo  int64           `json:"sequence_no"`
	Speaker     string          `json:"speaker"`
	Content     string          `json:"content"`
	StartMs     int64           `json:"start_ms"`
	EndMs       *int64          `json:"end_ms"`
	Interrupted bool            `json:"interrupted"`
	Citations   json.RawMessage `json:"citations"`
}

type ArtifactItem struct {
	SessionID           uuid.UUID       `json:"session_id"`
	Title               *string         `json:"title"`
	Description         *string         `json:"description"`
	Summary             string          `json:"summary"`
	KeyPoints           json.RawMessage `json:"key_points"`
	DetailedNotesMD     *string         `json:"detailed_notes_md"`
	UnresolvedQuestions json.RawMessage `json:"unresolved_questions"`
	RevisionTopics      json.RawMessage `json:"revision_topics"`
	NextTopics          json.RawMessage `json:"next_topics"`
	SourceReferences    json.RawMessage `json:"source_references"`
}

type SessionArtifactResponse struct {
	Status   string        `json:"status"`
	Artifact *ArtifactItem `json:"artifact"`
}

type archiveDocument struct {
	Turns []TranscriptTurnResponse `json:"turns"`
}
