package workspaces

import (
	"time"

	"desk/internal/utils"

	"github.com/google/uuid"
)

type CreateRequest struct {
	Title              utils.OptionalStringPatch `json:"title"`
	LearningObjective  utils.OptionalStringPatch `json:"learning_objective"`
	CustomInstructions utils.OptionalStringPatch `json:"custom_instructions"`
}

type PatchRequest struct {
	Title              utils.OptionalStringPatch `json:"title"`
	LearningObjective  utils.OptionalStringPatch `json:"learning_objective"`
	CustomInstructions utils.OptionalStringPatch `json:"custom_instructions"`
}

type WorkspaceResponse struct {
	WorkspaceID        uuid.UUID `json:"workspace_id"`
	Title              string    `json:"title"`
	LearningObjective  *string   `json:"learning_objective"`
	CustomInstructions *string   `json:"custom_instructions"`
	CreatedAt          time.Time `json:"created_at"`
	UpdatedAt          time.Time `json:"updated_at"`
}

type workspaceIdempotencyRef struct {
	WorkspaceID uuid.UUID `json:"workspace_id"`
}
