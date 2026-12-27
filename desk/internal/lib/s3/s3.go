package s3

import (
	"context"
	"errors"
	"fmt"
	"io"
	"strings"
	"time"

	"github.com/aws/aws-sdk-go-v2/aws"
	awsconfig "github.com/aws/aws-sdk-go-v2/config"
	"github.com/aws/aws-sdk-go-v2/credentials"
	"github.com/aws/aws-sdk-go-v2/service/s3"
	"github.com/aws/aws-sdk-go-v2/service/s3/types"
	"github.com/aws/smithy-go"
)

var ErrObjectNotFound = errors.New("s3 object not found")

type Client struct {
	s3Client      *s3.Client
	presignClient *s3.PresignClient
	bucket        string
}

type Params struct {
	Region       string
	AccessKey    string
	SecretKey    string
	Bucket       string
	Endpoint     string
	UsePathStyle bool
}

type PresignedUpload struct {
	Method    string            `json:"method"`
	URL       string            `json:"url"`
	Headers   map[string]string `json:"headers"`
	ExpiresAt time.Time         `json:"expires_at"`
}

type ObjectMeta struct {
	SizeBytes      int64
	ContentType    string
	ChecksumSHA256 string
	VersionID      string
	ETag           string
}

func New(ctx context.Context, p Params) (*Client, error) {
	opts := []func(*awsconfig.LoadOptions) error{
		awsconfig.WithRegion(p.Region),
	}
	if p.AccessKey != "" && p.SecretKey != "" {
		opts = append(opts, awsconfig.WithCredentialsProvider(
			credentials.NewStaticCredentialsProvider(p.AccessKey, p.SecretKey, ""),
		))
	}
	awsCfg, err := awsconfig.LoadDefaultConfig(ctx, opts...)
	if err != nil {
		return nil, fmt.Errorf("load aws config: %w", err)
	}

	s3Client := s3.NewFromConfig(awsCfg, func(o *s3.Options) {
		if strings.TrimSpace(p.Endpoint) != "" {
			o.BaseEndpoint = aws.String(strings.TrimSpace(p.Endpoint))
		}
		o.UsePathStyle = p.UsePathStyle
	})

	return &Client{
		s3Client:      s3Client,
		presignClient: s3.NewPresignClient(s3Client),
		bucket:        p.Bucket,
	}, nil
}

func (c *Client) PresignPutObject(ctx context.Context, key, contentType, checksumSHA256 string, ttl time.Duration) (*PresignedUpload, error) {
	expiresAt := time.Now().UTC().Add(ttl)
	in := &s3.PutObjectInput{
		Bucket:            aws.String(c.bucket),
		Key:               aws.String(key),
		ContentType:       aws.String(contentType),
		ChecksumSHA256:    aws.String(checksumSHA256),
		IfNoneMatch:       aws.String("*"),
		ChecksumAlgorithm: types.ChecksumAlgorithmSha256,
	}
	req, err := c.presignClient.PresignPutObject(ctx, in, s3.WithPresignExpires(ttl))
	if err != nil {
		return nil, fmt.Errorf("presign put object: %w", err)
	}
	return &PresignedUpload{
		Method: "PUT",
		URL:    req.URL,
		Headers: map[string]string{
			"Content-Type":          contentType,
			"x-amz-checksum-sha256": checksumSHA256,
			"If-None-Match":         "*",
		},
		ExpiresAt: expiresAt,
	}, nil
}

func (c *Client) PresignGetObject(ctx context.Context, key string, ttl time.Duration) (string, error) {
	req, err := c.presignClient.PresignGetObject(ctx, &s3.GetObjectInput{
		Bucket: aws.String(c.bucket),
		Key:    aws.String(key),
	}, s3.WithPresignExpires(ttl))
	if err != nil {
		return "", fmt.Errorf("presign get object: %w", err)
	}
	return req.URL, nil
}

func (c *Client) PutObject(ctx context.Context, key, contentType, checksumSHA256 string, body []byte) (*ObjectMeta, error) {
	out, err := c.s3Client.PutObject(ctx, &s3.PutObjectInput{
		Bucket:            aws.String(c.bucket),
		Key:               aws.String(key),
		ContentType:       aws.String(contentType),
		ContentLength:     aws.Int64(int64(len(body))),
		ChecksumSHA256:    aws.String(checksumSHA256),
		ChecksumAlgorithm: types.ChecksumAlgorithmSha256,
		Body:              strings.NewReader(string(body)),
	})
	if err != nil {
		return nil, fmt.Errorf("put object: %w", err)
	}
	return &ObjectMeta{
		SizeBytes:      int64(len(body)),
		ContentType:    contentType,
		ChecksumSHA256: aws.ToString(out.ChecksumSHA256),
		VersionID:      aws.ToString(out.VersionId),
		ETag:           strings.Trim(aws.ToString(out.ETag), `"`),
	}, nil
}

func (c *Client) HeadObject(ctx context.Context, key string) (*ObjectMeta, error) {
	out, err := c.s3Client.HeadObject(ctx, &s3.HeadObjectInput{
		Bucket:       aws.String(c.bucket),
		Key:          aws.String(key),
		ChecksumMode: types.ChecksumModeEnabled,
	})
	if err != nil {
		if isNotFound(err) {
			return nil, ErrObjectNotFound
		}
		return nil, fmt.Errorf("head object: %w", err)
	}
	return &ObjectMeta{
		SizeBytes:      aws.ToInt64(out.ContentLength),
		ContentType:    aws.ToString(out.ContentType),
		ChecksumSHA256: aws.ToString(out.ChecksumSHA256),
		VersionID:      aws.ToString(out.VersionId),
		ETag:           strings.Trim(aws.ToString(out.ETag), `"`),
	}, nil
}

func (c *Client) GetObject(ctx context.Context, key string, maxBytes int64) ([]byte, *ObjectMeta, error) {
	out, err := c.s3Client.GetObject(ctx, &s3.GetObjectInput{
		Bucket:       aws.String(c.bucket),
		Key:          aws.String(key),
		ChecksumMode: types.ChecksumModeEnabled,
	})
	if err != nil {
		if isNotFound(err) {
			return nil, nil, ErrObjectNotFound
		}
		return nil, nil, fmt.Errorf("get object: %w", err)
	}
	defer out.Body.Close()

	var reader io.Reader = out.Body
	if maxBytes > 0 {
		reader = io.LimitReader(out.Body, maxBytes+1)
	}
	data, err := io.ReadAll(reader)
	if err != nil {
		return nil, nil, fmt.Errorf("read object body: %w", err)
	}
	meta := &ObjectMeta{
		SizeBytes:      aws.ToInt64(out.ContentLength),
		ContentType:    aws.ToString(out.ContentType),
		ChecksumSHA256: aws.ToString(out.ChecksumSHA256),
		VersionID:      aws.ToString(out.VersionId),
		ETag:           strings.Trim(aws.ToString(out.ETag), `"`),
	}
	return data, meta, nil
}

func (c *Client) DeleteObject(ctx context.Context, key string) error {
	_, err := c.s3Client.DeleteObject(ctx, &s3.DeleteObjectInput{
		Bucket: aws.String(c.bucket),
		Key:    aws.String(key),
	})
	if err != nil {
		return fmt.Errorf("delete object: %w", err)
	}
	return nil
}

// EnsureBucket creates the bucket if missing (used in local dev/integration tests).
func (c *Client) EnsureBucket(ctx context.Context) error {
	_, err := c.s3Client.HeadBucket(ctx, &s3.HeadBucketInput{
		Bucket: aws.String(c.bucket),
	})
	if err == nil {
		return nil
	}
	_, err = c.s3Client.CreateBucket(ctx, &s3.CreateBucketInput{
		Bucket: aws.String(c.bucket),
	})
	if err != nil {
		var owned *types.BucketAlreadyOwnedByYou
		var exists *types.BucketAlreadyExists
		if errors.As(err, &owned) || errors.As(err, &exists) {
			return nil
		}
		return fmt.Errorf("create bucket: %w", err)
	}
	return nil
}

func isNotFound(err error) bool {
	var nf *types.NotFound
	var nk *types.NoSuchKey
	if errors.As(err, &nf) || errors.As(err, &nk) {
		return true
	}
	var apiErr smithy.APIError
	if errors.As(err, &apiErr) {
		return apiErr.ErrorCode() == "NotFound" || apiErr.ErrorCode() == "NoSuchKey" || apiErr.ErrorCode() == "404"
	}
	return false
}
