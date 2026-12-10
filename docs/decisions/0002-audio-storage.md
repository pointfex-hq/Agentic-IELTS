# Audio storage and delivery

Status: accepted (L-10).

## Decision

Audio objects are stored with keys `audio/{audio_id}.mp3` in one of two backends:

- `AUDIO_STORE=local` (development and tests): a directory on disk, `var/audio` by
  default, behind the signed `/api/v1/audio/files/{key}` endpoint.
- `AUDIO_STORE=s3` (deployment): an S3-compatible bucket, reached only through
  boto3 presigned `GetObject` URLs.

Both URL types expire after 15 minutes (`AUDIO_URL_TTL` in the API, `ttl=900` in the
store helper). Local URLs are HMAC-SHA256 signed over the object key and expiry using
`AUDIO_URL_SECRET`; the endpoint verifies the signature and expiry before opening the
file and never exposes the directory directly.

The local file endpoint supports one HTTP `Range` request at a time and answers `206`
with `Content-Range`, `Content-Length`, `Content-Type` and
`Cache-Control: private, no-store`. Invalid or expired URLs answer `403`.

## Bucket policy: no public access

The bucket must have all four S3 Block Public Access settings enabled and no public
bucket policy or ACL. Only the API's IAM role may read and write `audio/*`. Example
bucket policy (replace `ACCOUNT`, `ROLE` and `BUCKET`):

```json
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Sid": "ApiRoleOnly",
      "Effect": "Allow",
      "Principal": {"AWS": "arn:aws:iam::ACCOUNT:role/ROLE"},
      "Action": ["s3:GetObject", "s3:PutObject", "s3:DeleteObject"],
      "Resource": "arn:aws:s3:::BUCKET/audio/*"
    },
    {
      "Sid": "DenyInsecureTransport",
      "Effect": "Deny",
      "Principal": "*",
      "Action": "s3:*",
      "Resource": ["arn:aws:s3:::BUCKET", "arn:aws:s3:::BUCKET/*"],
      "Condition": {"Bool": {"aws:SecureTransport": "false"}}
    }
  ]
}
```

Presigned URLs are signed with the API role's credentials and grant temporary
`GetObject` access to one key. They are not a public bucket policy: once the URL
expires, the link stops working even if it was copied or shared.

Recommended bucket settings:

- Default encryption (SSE-S3 or SSE-KMS) on.
- Versioning off (audio files are immutable by key) or on with a lifecycle rule.
- CORS allows `GET` from the web origin, with `Range` in
  `Access-Control-Allow-Headers`, if the browser fetches presigned S3 URLs directly.
- The API role's policy is scoped to `audio/*`; no `ListBucket` is required at run time.

## Assumptions

- `AUDIO_LOCAL_ROOT` is not part of the documented environment (MASTER_CONTEXT §13);
  local storage defaults to `var/audio` at the repository root. Tests and other
  callers pass their own root to `LocalAudioStore`.
- `S3_ENDPOINT` is optional; empty means AWS S3. `S3_ACCESS_KEY` and `S3_SECRET_KEY`
  are optional so an instance role can supply credentials.
- Audio files are MP3s; there is no transcoding in L-10.
