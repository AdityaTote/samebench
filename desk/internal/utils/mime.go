package utils

import (
	"path/filepath"
	"strings"
)

// ClassifySourceMIME maps an allowed MIME type to the schema content_type enum and extension.
func ClassifySourceMIME(mimeType string) (contentType, ext string, ok bool) {
	switch strings.ToLower(strings.TrimSpace(mimeType)) {
	case "application/pdf":
		return "document", ".pdf", true
	case "application/msword":
		return "document", ".doc", true
	case "application/vnd.ms-powerpoint":
		return "document", ".ppt", true
	case "application/vnd.openxmlformats-officedocument.wordprocessingml.document":
		return "document", ".docx", true
	case "application/vnd.openxmlformats-officedocument.presentationml.presentation":
		return "document", ".pptx", true
	case "text/plain":
		return "text", ".txt", true
	case "text/markdown":
		return "text", ".md", true
	case "text/vtt":
		return "text", ".vtt", true
	case "application/x-subrip", "application/srt":
		return "text", ".srt", true
	case "image/png":
		return "image", ".png", true
	case "image/jpeg":
		return "image", ".jpg", true
	case "image/webp":
		return "image", ".webp", true
	case "audio/mpeg":
		return "audio", ".mp3", true
	case "audio/wav":
		return "audio", ".wav", true
	case "audio/mp4", "audio/x-m4a":
		return "audio", ".m4a", true
	case "video/mp4":
		return "video", ".mp4", true
	case "video/webm":
		return "video", ".webm", true
	default:
		return "", "", false
	}
}

// ClassifyAvatarMIME allows PNG, JPEG and WebP only.
func ClassifyAvatarMIME(mimeType string) (ext string, ok bool) {
	switch strings.ToLower(strings.TrimSpace(mimeType)) {
	case "image/png":
		return ".png", true
	case "image/jpeg":
		return ".jpg", true
	case "image/webp":
		return ".webp", true
	default:
		return "", false
	}
}

// SafeFilename strips directory traversal components and bounds length.
func SafeFilename(name string) string {
	base := filepath.Base(strings.TrimSpace(name))
	if base == "." || base == "/" || base == "" {
		return "upload"
	}
	if len(base) > 200 {
		ext := filepath.Ext(base)
		base = base[:200-len(ext)] + ext
	}
	return base
}
