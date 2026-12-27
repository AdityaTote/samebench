package utils

import (
	"encoding/json"
	"net/http"
)

type Envelope struct {
	Status  string `json:"status"`
	Message string `json:"message"`
	Data    any    `json:"data"`
}

type FieldError struct {
	Field  string `json:"field"`
	Reason string `json:"reason"`
}

type ErrorData struct {
	Code      string       `json:"code"`
	Fields    []FieldError `json:"fields,omitempty"`
	SessionID string       `json:"session_id,omitempty"`
}

type ListData[T any] struct {
	Items      []T     `json:"items"`
	NextCursor *string `json:"next_cursor"`
}

func NewList[T any](items []T, nextCursor *string) ListData[T] {
	if items == nil {
		items = []T{}
	}
	return ListData[T]{Items: items, NextCursor: nextCursor}
}

func Success(w http.ResponseWriter, statusCode int, message string, data any) {
	writeJSON(w, statusCode, Envelope{
		Status:  "success",
		Message: message,
		Data:    data,
	})
}

func Error(w http.ResponseWriter, statusCode int, errCode, message string) {
	writeJSON(w, statusCode, Envelope{
		Status:  "error",
		Message: message,
		Data:    ErrorData{Code: errCode},
	})
}

func ErrorWithFields(w http.ResponseWriter, statusCode int, errCode, message string, fields []FieldError) {
	writeJSON(w, statusCode, Envelope{
		Status:  "error",
		Message: message,
		Data:    ErrorData{Code: errCode, Fields: fields},
	})
}

func ErrorWithSessionID(w http.ResponseWriter, statusCode int, errCode, message, sessionID string) {
	writeJSON(w, statusCode, Envelope{
		Status:  "error",
		Message: message,
		Data:    ErrorData{Code: errCode, SessionID: sessionID},
	})
}

func writeJSON(w http.ResponseWriter, statusCode int, body Envelope) {
	w.Header().Set("Content-Type", "application/json; charset=utf-8")
	w.WriteHeader(statusCode)
	_ = json.NewEncoder(w).Encode(body)
}
