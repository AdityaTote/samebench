package oauth

import (
	"context"
	"crypto/rsa"
	"encoding/base64"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"math/big"
	"net/http"
	"net/url"
	"strings"
	"sync"
	"time"

	"github.com/golang-jwt/jwt/v5"
)

var (
	ErrDisabled     = errors.New("google oauth is not configured")
	ErrInvalidProof = errors.New("invalid google proof")
)

const (
	googleAuthURL  = "https://accounts.google.com/o/oauth2/v2/auth"
	googleTokenURL = "https://oauth2.googleapis.com/token"
	googleJWKSURL  = "https://www.googleapis.com/oauth2/v3/certs"
)

type GoogleUser struct {
	Subject       string
	Email         string
	EmailVerified bool
	Name          string
}

type GoogleClient struct {
	clientID        string
	clientSecret    string
	redirectURI     string
	linkRedirectURI string
	scopes          []string
	httpClient      *http.Client

	jwksMu     sync.Mutex
	jwksKeys   map[string]*rsa.PublicKey
	jwksExpiry time.Time
}

type GoogleParams struct {
	ClientID        string
	ClientSecret    string
	RedirectURI     string
	LinkRedirectURI string
	Scopes          []string
}

func NewGoogleClient(p GoogleParams) *GoogleClient {
	return &GoogleClient{
		clientID:        p.ClientID,
		clientSecret:    p.ClientSecret,
		redirectURI:     p.RedirectURI,
		linkRedirectURI: p.LinkRedirectURI,
		scopes:          p.Scopes,
		httpClient:      &http.Client{Timeout: 10 * time.Second},
		jwksKeys:        make(map[string]*rsa.PublicKey),
	}
}

func (c *GoogleClient) Enabled() bool {
	return c != nil && c.clientID != "" && c.clientSecret != "" && c.redirectURI != ""
}

func (c *GoogleClient) AuthURL(purpose, state, nonce, codeChallenge string) (string, error) {
	if !c.Enabled() {
		return "", ErrDisabled
	}
	redirect := c.redirectURI
	if purpose == "link" && c.linkRedirectURI != "" {
		redirect = c.linkRedirectURI
	}
	q := url.Values{}
	q.Set("client_id", c.clientID)
	q.Set("redirect_uri", redirect)
	q.Set("response_type", "code")
	q.Set("scope", strings.Join(c.scopes, " "))
	q.Set("state", state)
	q.Set("nonce", nonce)
	q.Set("code_challenge", codeChallenge)
	q.Set("code_challenge_method", "S256")
	q.Set("prompt", "select_account")
	return googleAuthURL + "?" + q.Encode(), nil
}

type tokenResponse struct {
	IDToken string `json:"id_token"`
}

func (c *GoogleClient) ExchangeAndVerify(ctx context.Context, purpose, code, codeVerifier, expectedNonce string) (*GoogleUser, error) {
	if !c.Enabled() {
		return nil, ErrDisabled
	}
	redirect := c.redirectURI
	if purpose == "link" && c.linkRedirectURI != "" {
		redirect = c.linkRedirectURI
	}
	form := url.Values{}
	form.Set("client_id", c.clientID)
	form.Set("client_secret", c.clientSecret)
	form.Set("code", code)
	form.Set("code_verifier", codeVerifier)
	form.Set("redirect_uri", redirect)
	form.Set("grant_type", "authorization_code")

	req, err := http.NewRequestWithContext(ctx, http.MethodPost, googleTokenURL, strings.NewReader(form.Encode()))
	if err != nil {
		return nil, fmt.Errorf("build token request: %w", err)
	}
	req.Header.Set("Content-Type", "application/x-www-form-urlencoded")

	res, err := c.httpClient.Do(req)
	if err != nil {
		return nil, fmt.Errorf("%w: exchange failed", ErrInvalidProof)
	}
	defer res.Body.Close()

	if res.StatusCode != http.StatusOK {
		_, _ = io.Copy(io.Discard, io.LimitReader(res.Body, 4096))
		return nil, ErrInvalidProof
	}

	var tr tokenResponse
	if err := json.NewDecoder(io.LimitReader(res.Body, 64*1024)).Decode(&tr); err != nil || tr.IDToken == "" {
		return nil, ErrInvalidProof
	}
	return c.VerifyIDToken(ctx, tr.IDToken, expectedNonce)
}

type googleIDClaims struct {
	Email         string `json:"email"`
	EmailVerified bool   `json:"email_verified"`
	Nonce         string `json:"nonce"`
	Name          string `json:"name"`
	jwt.RegisteredClaims
}

func (c *GoogleClient) VerifyIDToken(ctx context.Context, rawToken, expectedNonce string) (*GoogleUser, error) {
	claims := &googleIDClaims{}
	tok, err := jwt.ParseWithClaims(rawToken, claims, func(t *jwt.Token) (any, error) {
		if t.Method.Alg() != jwt.SigningMethodRS256.Alg() {
			return nil, ErrInvalidProof
		}
		kid, _ := t.Header["kid"].(string)
		if kid == "" {
			return nil, ErrInvalidProof
		}
		return c.getPublicKey(ctx, kid)
	}, jwt.WithAudience(c.clientID), jwt.WithExpirationRequired())
	if err != nil || !tok.Valid {
		return nil, ErrInvalidProof
	}
	if claims.Issuer != "https://accounts.google.com" && claims.Issuer != "accounts.google.com" {
		return nil, ErrInvalidProof
	}
	if claims.Nonce == "" || claims.Nonce != expectedNonce {
		return nil, ErrInvalidProof
	}
	if strings.TrimSpace(claims.Subject) == "" {
		return nil, ErrInvalidProof
	}
	return &GoogleUser{
		Subject:       claims.Subject,
		Email:         strings.ToLower(strings.TrimSpace(claims.Email)),
		EmailVerified: claims.EmailVerified,
		Name:          strings.TrimSpace(claims.Name),
	}, nil
}

type jwkDoc struct {
	Keys []struct {
		Kid string `json:"kid"`
		Kty string `json:"kty"`
		N   string `json:"n"`
		E   string `json:"e"`
	} `json:"keys"`
}

func (c *GoogleClient) getPublicKey(ctx context.Context, kid string) (*rsa.PublicKey, error) {
	c.jwksMu.Lock()
	if key, ok := c.jwksKeys[kid]; ok && time.Now().UTC().Before(c.jwksExpiry) {
		c.jwksMu.Unlock()
		return key, nil
	}
	c.jwksMu.Unlock()

	if err := c.refreshJWKS(ctx); err != nil {
		return nil, err
	}

	c.jwksMu.Lock()
	defer c.jwksMu.Unlock()
	key, ok := c.jwksKeys[kid]
	if !ok {
		return nil, ErrInvalidProof
	}
	return key, nil
}

func (c *GoogleClient) refreshJWKS(ctx context.Context) error {
	req, err := http.NewRequestWithContext(ctx, http.MethodGet, googleJWKSURL, nil)
	if err != nil {
		return err
	}
	res, err := c.httpClient.Do(req)
	if err != nil {
		return fmt.Errorf("fetch google jwks: %w", err)
	}
	defer res.Body.Close()
	if res.StatusCode != http.StatusOK {
		return fmt.Errorf("google jwks status %d", res.StatusCode)
	}
	var doc jwkDoc
	if err := json.NewDecoder(io.LimitReader(res.Body, 128*1024)).Decode(&doc); err != nil {
		return fmt.Errorf("decode google jwks: %w", err)
	}
	keys := make(map[string]*rsa.PublicKey, len(doc.Keys))
	for _, k := range doc.Keys {
		if k.Kty != "RSA" || k.Kid == "" {
			continue
		}
		nb, err := base64.RawURLEncoding.DecodeString(k.N)
		if err != nil {
			continue
		}
		eb, err := base64.RawURLEncoding.DecodeString(k.E)
		if err != nil {
			continue
		}
		exp := 0
		for _, b := range eb {
			exp = (exp << 8) | int(b)
		}
		if exp <= 0 {
			continue
		}
		keys[k.Kid] = &rsa.PublicKey{
			N: new(big.Int).SetBytes(nb),
			E: exp,
		}
	}
	c.jwksMu.Lock()
	c.jwksKeys = keys
	c.jwksExpiry = time.Now().UTC().Add(1 * time.Hour)
	c.jwksMu.Unlock()
	return nil
}
