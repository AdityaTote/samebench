# Onboarding and profile

[Desk](../README.md) / [API directory](README.md) · [Shared rules](shared.md)

To change the photo later, reserve an avatar upload, PUT the bytes to S3, then send the returned receipt to the profile PATCH route.

#### Prepare a profile photo

| Field | Contract |
| --- | --- |
| Route | `POST /api/v1/profile/avatar/uploads` |
| Request headers | `Authorization: Bearer {access_token}` · `Idempotency-Key: {new_request_uuid}` · `Content-Type: application/json` |
| Request body | `{"filename":"profile.png","mime_type":"image/png","size_bytes":38240,"checksum_sha256":"example-base64-sha256"}` |
| 201 JSON | `{"status":"success","message":"Avatar upload prepared.","data":{"upload":{"method":"PUT","url":"https://storage.example.com/avatar-upload?signature=example","headers":{"Content-Type":"image/png","x-amz-checksum-sha256":"example-base64-sha256","If-None-Match":"*"},"expires_at":"2026-12-26T09:10:00Z"},"avatar_upload_token":"example-avatar-receipt"}}` |
| What Desk does | Reserve a private image key for this learner. PUT the image to data.upload.url, then pass the receipt to onboarding or profile PATCH. |
| Other outcomes | 413 TOO_LARGE, 415 UNSUPPORTED_TYPE |

#### Finish onboarding

| Field | Contract |
| --- | --- |
| Route | `PATCH /api/v1/onboarding` |
| Request headers | `Authorization: Bearer {access_token}` · `Content-Type: application/json` |
| Request body | `{"display_name":"Aditya","preferred_language":"en-IN","preferences":{"depth":"intermediate","pace":"normal","examples":"practical"},"avatar_upload_token":"example-avatar-receipt"}` |
| 200 JSON | `{"status":"success","message":"Onboarding complete.","data":{"user_id":"80000000-0000-4000-8000-000000000001","email":"learner@example.com","display_name":"Aditya","preferred_language":"en-IN","preferences":{"depth":"intermediate","pace":"normal","examples":"practical"},"avatar_url":"https://storage.example.com/avatar?signature=example","onboarding":false,"updated_at":"2026-12-26T09:00:00Z"}}` |
| What Desk does | A display name is required. Language, preferences and an uploaded photo are optional. Verify the receipt when supplied. Save the completion marker with the updates. |
| Other outcomes | 409 UPLOAD_NOT_FOUND, 422 INVALID_AVATAR |

#### Read my profile

| Field | Contract |
| --- | --- |
| Route | `GET /api/v1/profile` |
| Request headers | `Authorization: Bearer {access_token}` |
| Request body | None |
| 200 JSON | `{"status":"success","message":"Profile loaded.","data":{"user_id":"80000000-0000-4000-8000-000000000001","email":"learner@example.com","display_name":"Aditya","preferred_language":"en-IN","preferences":{"depth":"intermediate","pace":"normal","examples":"practical"},"avatar_url":"https://storage.example.com/avatar?signature=example","onboarding":false,"updated_at":"2026-12-26T09:00:00Z"}}` |
| What Desk does | Resolve a short-lived image read URL or return null. Keep internal memory and private keys out of the response. |

#### Update my profile or apply a photo

| Field | Contract |
| --- | --- |
| Route | `PATCH /api/v1/profile` |
| Request headers | `Authorization: Bearer {access_token}` · `Content-Type: application/json` |
| Request body | `{"avatar_upload_token":"example-avatar-receipt"}` |
| 200 JSON | `{"status":"success","message":"Profile updated.","data":{"user_id":"80000000-0000-4000-8000-000000000001","email":"learner@example.com","display_name":"Aditya","preferred_language":"en-IN","preferences":{"depth":"intermediate","pace":"normal","examples":"practical"},"avatar_url":"https://storage.example.com/avatar?signature=example","onboarding":false,"updated_at":"2026-12-26T09:00:00Z"}}` |
| What Desk does | Accept any nonempty subset of display_name, preferred_language, preferences and avatar_upload_token. Null removes the photo or clears the corresponding nullable field. |
| Other outcomes | 409 UPLOAD_NOT_FOUND, 422 INVALID_AVATAR |

#### Reset my editable profile

| Field | Contract |
| --- | --- |
| Route | `DELETE /api/v1/profile` |
| Request headers | `Authorization: Bearer {access_token}` |
| Request body | None |
| 200 JSON | `{"status":"success","message":"Profile reset.","data":null}` |
| What Desk does | Clear explicit profile fields and restart onboarding. Preserve login, trial, workspaces and learned observations. |

Registration creates the one-to-one profile. A separate public create route would duplicate that write. Reset clears the avatar, name, language and explicit preferences. It preserves account access, learned observations, workspace history and trial time. Account erasure requires a separate policy.

**Onboarding request** also shows the editable profile fields. Avatar upload is optional.

```json
{
  "display_name": "Aditya",
  "preferred_language": "en-IN",
  "preferences": {
    "depth": "intermediate",
    "pace": "normal",
    "examples": "practical"
  },
  "avatar_upload_token": "example-avatar-receipt"
}
```

**Profile data**

```json
{
  "user_id": "80000000-0000-4000-8000-000000000001",
  "email": "learner@example.com",
  "display_name": "Aditya",
  "preferred_language": "en-IN",
  "preferences": {"depth":"intermediate","pace":"normal","examples":"practical"},
  "avatar_url": "https://storage.example.com/avatar?signature=example",
  "onboarding": false,
  "updated_at": "2026-12-26T09:00:00Z"
}
```

`onboarding` is true while `user_profiles.onboarding_completed_at IS NULL`. Desk sets the timestamp on successful setup and clears it on profile reset. Exclude the column from editable input. A preferences PATCH cannot change it. A provider-supplied display name never completes onboarding.

### How the avatar upload works

The **presigned URL** gives the browser permission to write one file to one S3 location. The **avatar_upload_token** is a receipt for Desk. It identifies the reservation and its owner. The receipt goes back to Desk after upload. It gives no permission to access S3 or sign in.

1. Ask Desk for an avatar reservation. Desk accepts PNG, JPEG or WebP up to 5 MiB. It returns a PUT URL and an opaque receipt bound to the authenticated learner, a new private key, the expected size, MIME type, checksum and expiry.

2. Send the file to S3 with the exact headers in `data.upload.headers`. Use the same PUT procedure as a [source upload](sources.md). Keep the receipt in the browser until the upload succeeds.

3. Send `{"avatar_upload_token":"example-avatar-receipt"}` to `PATCH /api/v1/profile` or include it in onboarding. Desk checks the receipt, user, storage metadata and decoded image before saving `user_profiles.avatar_key`. A missing, expired or foreign receipt cannot attach a photo. Keep the old avatar on failure.

The next profile response contains a temporary read URL. Set the token field to null to remove the avatar, or omit it to leave the avatar unchanged. The standard profile flow queues **zero ingestion jobs**. Only the photo goes into S3. Login credentials stay out of object storage.

Next · [Workspaces](workspaces.md)
