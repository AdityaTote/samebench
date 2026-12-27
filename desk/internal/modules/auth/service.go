package auth

import (
	"context"
	"errors"
	"fmt"
	"net/mail"
	"strings"
	"time"

	"desk/internal/lib/oauth"
	"desk/internal/lib/tokens"
	"desk/internal/modules/auth/repository"
	"desk/internal/utils"

	"github.com/google/uuid"
	"github.com/jackc/pgx/v5"
	"github.com/jackc/pgx/v5/pgconn"
	"github.com/jackc/pgx/v5/pgxpool"
)

type OAuthProvider interface {
	Enabled() bool
	AuthURL(purpose, state, nonce, codeChallenge string) (string, error)
	ExchangeAndVerify(ctx context.Context, purpose, code, codeVerifier, expectedNonce string) (*oauth.GoogleUser, error)
}

type Service struct {
	pool       *pgxpool.Pool
	q          *repository.Queries
	tokens     *tokens.Manager
	google     OAuthProvider
	refreshTTL time.Duration
	oauthTxTTL time.Duration
}

type ServiceParams struct {
	Pool       *pgxpool.Pool
	Tokens     *tokens.Manager
	Google     OAuthProvider
	RefreshTTL time.Duration
	OAuthTxTTL time.Duration
}

func NewService(p ServiceParams) *Service {
	return &Service{
		pool:       p.Pool,
		q:          repository.New(p.Pool),
		tokens:     p.Tokens,
		google:     p.Google,
		refreshTTL: p.RefreshTTL,
		oauthTxTTL: p.OAuthTxTTL,
	}
}

func (s *Service) IsAuthSessionActive(ctx context.Context, userID, sessionID uuid.UUID) (bool, error) {
	return s.q.IsAuthSessionActive(ctx, repository.IsAuthSessionActiveParams{
		ID:     sessionID,
		UserID: userID,
	})
}

func (s *Service) Signup(ctx context.Context, req CredentialRequest) (*AuthResult, error) {
	email, fields := validateCredentials(req.Email, req.Password, true)
	if len(fields) > 0 {
		return nil, &ValidationError{Fields: fields}
	}

	pwHash, err := utils.HashPassword(req.Password)
	if err != nil {
		return nil, fmt.Errorf("hash password: %w", err)
	}

	tx, err := s.pool.Begin(ctx)
	if err != nil {
		return nil, fmt.Errorf("begin signup tx: %w", err)
	}
	defer func() { _ = tx.Rollback(context.Background()) }()
	qtx := s.q.WithTx(tx)

	user, err := qtx.CreateUser(ctx, repository.CreateUserParams{
		Email:        email,
		PasswordHash: &pwHash,
	})
	if err != nil {
		if isUniqueViolation(err) {
			return nil, ErrAccountExists
		}
		return nil, fmt.Errorf("create user: %w", err)
	}

	if err := qtx.CreateUserProfile(ctx, repository.CreateUserProfileParams{
		UserID: user.ID,
	}); err != nil {
		return nil, fmt.Errorf("create profile: %w", err)
	}
	if err := qtx.EnsureTrialEntitlement(ctx, user.ID); err != nil {
		return nil, fmt.Errorf("create trial entitlement: %w", err)
	}

	rawRefresh, err := utils.RandomToken(32)
	if err != nil {
		return nil, err
	}
	refreshHash := utils.SHA256Hex([]byte(rawRefresh))
	sessionID, err := qtx.CreateAuthSession(ctx, repository.CreateAuthSessionParams{
		UserID:           user.ID,
		RefreshTokenHash: refreshHash,
		ExpiresAt:        time.Now().UTC().Add(s.refreshTTL),
	})
	if err != nil {
		return nil, fmt.Errorf("create auth session: %w", err)
	}

	if err := tx.Commit(ctx); err != nil {
		return nil, fmt.Errorf("commit signup tx: %w", err)
	}

	accessToken, expiresIn, err := s.tokens.SignAccessToken(user.ID, sessionID)
	if err != nil {
		return nil, err
	}

	return &AuthResult{
		Response: AuthResponse{
			UserID:      user.ID,
			Onboarding:  true,
			AccessToken: accessToken,
			TokenType:   "Bearer",
			ExpiresIn:   expiresIn,
		},
		RefreshToken: rawRefresh,
		Created:      true,
	}, nil
}

func (s *Service) Signin(ctx context.Context, req CredentialRequest) (*AuthResult, error) {
	email := strings.ToLower(strings.TrimSpace(req.Email))
	if email == "" || req.Password == "" {
		return nil, ErrInvalidCredentials
	}

	user, err := s.q.GetUserByEmail(ctx, email)
	if err != nil {
		if errors.Is(err, pgx.ErrNoRows) {
			return nil, ErrInvalidCredentials
		}
		return nil, fmt.Errorf("get user by email: %w", err)
	}
	if user.DeletedAt != nil || user.PasswordHash == nil || !utils.VerifyPassword(req.Password, *user.PasswordHash) {
		return nil, ErrInvalidCredentials
	}
	if user.Status != "active" {
		return nil, ErrAccountRestricted
	}

	return s.issueLogin(ctx, user.ID, false)
}

func (s *Service) Refresh(ctx context.Context, rawRefresh string) (*AuthResult, error) {
	rawRefresh = strings.TrimSpace(rawRefresh)
	if rawRefresh == "" {
		return nil, ErrInvalidRefresh
	}
	oldHash := utils.SHA256Hex([]byte(rawRefresh))

	tx, err := s.pool.Begin(ctx)
	if err != nil {
		return nil, fmt.Errorf("begin refresh tx: %w", err)
	}
	defer func() { _ = tx.Rollback(context.Background()) }()
	qtx := s.q.WithTx(tx)

	sess, err := qtx.GetAuthSessionForUpdate(ctx, oldHash)
	if err != nil {
		if errors.Is(err, pgx.ErrNoRows) {
			return nil, ErrInvalidRefresh
		}
		return nil, fmt.Errorf("get auth session: %w", err)
	}
	if sess.RevokedAt != nil || !sess.ExpiresAt.After(time.Now().UTC()) || sess.UserDeletedAt != nil || sess.UserStatus != "active" {
		return nil, ErrInvalidRefresh
	}

	newRefresh, err := utils.RandomToken(32)
	if err != nil {
		return nil, err
	}
	newHash := utils.SHA256Hex([]byte(newRefresh))
	if err := qtx.RotateAuthSession(ctx, repository.RotateAuthSessionParams{
		ID:               sess.ID,
		RefreshTokenHash: newHash,
		ExpiresAt:        time.Now().UTC().Add(s.refreshTTL),
	}); err != nil {
		return nil, fmt.Errorf("rotate auth session: %w", err)
	}

	onboarding, err := qtx.GetOnboardingIncomplete(ctx, sess.UserID)
	if err != nil {
		if errors.Is(err, pgx.ErrNoRows) {
			onboarding = true
		} else {
			return nil, fmt.Errorf("get onboarding status: %w", err)
		}
	}

	if err := tx.Commit(ctx); err != nil {
		return nil, fmt.Errorf("commit refresh tx: %w", err)
	}

	accessToken, expiresIn, err := s.tokens.SignAccessToken(sess.UserID, sess.ID)
	if err != nil {
		return nil, err
	}

	return &AuthResult{
		Response: AuthResponse{
			UserID:      sess.UserID,
			Onboarding:  onboarding,
			AccessToken: accessToken,
			TokenType:   "Bearer",
			ExpiresIn:   expiresIn,
		},
		RefreshToken: newRefresh,
	}, nil
}

func (s *Service) Logout(ctx context.Context, rawRefresh string) error {
	rawRefresh = strings.TrimSpace(rawRefresh)
	if rawRefresh == "" {
		return nil
	}
	hash := utils.SHA256Hex([]byte(rawRefresh))
	if err := s.q.RevokeAuthSessionByHash(ctx, hash); err != nil {
		return fmt.Errorf("revoke auth session: %w", err)
	}
	return nil
}

func (s *Service) StartGoogleSignin(ctx context.Context) (*OAuthStartResult, error) {
	if s.google == nil || !s.google.Enabled() {
		return nil, oauth.ErrDisabled
	}
	return s.startGoogleTx(ctx, "signin", nil, nil)
}

func (s *Service) StartGoogleLink(ctx context.Context, userID, authSessionID uuid.UUID, password string) (*OAuthStartResult, error) {
	if s.google == nil || !s.google.Enabled() {
		return nil, oauth.ErrDisabled
	}
	if password == "" {
		return nil, ErrInvalidCredentials
	}
	user, err := s.q.GetUserByID(ctx, userID)
	if err != nil {
		return nil, ErrInvalidCredentials
	}
	if user.DeletedAt != nil || user.Status != "active" {
		return nil, ErrAccountRestricted
	}
	if user.PasswordHash == nil || !utils.VerifyPassword(password, *user.PasswordHash) {
		return nil, ErrInvalidCredentials
	}
	if _, err := s.q.GetAuthIdentityByUserID(ctx, userID); err == nil {
		return nil, ErrAlreadyLinked
	} else if !errors.Is(err, pgx.ErrNoRows) {
		return nil, fmt.Errorf("check linked identity: %w", err)
	}
	return s.startGoogleTx(ctx, "link", &userID, &authSessionID)
}

func (s *Service) startGoogleTx(ctx context.Context, purpose string, userID, authSessionID *uuid.UUID) (*OAuthStartResult, error) {
	state, err := utils.RandomToken(32)
	if err != nil {
		return nil, err
	}
	cookieVal, err := utils.RandomToken(32)
	if err != nil {
		return nil, err
	}
	nonce, err := utils.RandomToken(24)
	if err != nil {
		return nil, err
	}
	verifier, err := utils.RandomToken(32)
	if err != nil {
		return nil, err
	}
	challenge := utils.PKCES256Challenge(verifier)

	expiresAt := time.Now().UTC().Add(s.oauthTxTTL)
	if err := s.q.CreateOAuthTransaction(ctx, repository.CreateOAuthTransactionParams{
		Purpose:       purpose,
		StateHash:     utils.SHA256Hex([]byte(state)),
		CookieHash:    utils.SHA256Hex([]byte(cookieVal)),
		Nonce:         nonce,
		PkceVerifier:  verifier,
		UserID:        userID,
		AuthSessionID: authSessionID,
		ExpiresAt:     expiresAt,
	}); err != nil {
		return nil, fmt.Errorf("create oauth transaction: %w", err)
	}

	authURL, err := s.google.AuthURL(purpose, state, nonce, challenge)
	if err != nil {
		return nil, err
	}
	return &OAuthStartResult{
		Response: OAuthStartResponse{
			URL:       authURL,
			ExpiresIn: int(s.oauthTxTTL.Seconds()),
		},
		CookieValue: cookieVal,
	}, nil
}

func (s *Service) FinishGoogleSignin(ctx context.Context, cookieVal string, req OAuthCallbackRequest) (*AuthResult, error) {
	if s.google == nil || !s.google.Enabled() {
		return nil, oauth.ErrDisabled
	}
	if strings.TrimSpace(cookieVal) == "" || strings.TrimSpace(req.State) == "" || strings.TrimSpace(req.Code) == "" {
		return nil, ErrInvalidOAuthState
	}

	oauthTx, err := s.q.ConsumeOAuthTransaction(ctx, repository.ConsumeOAuthTransactionParams{
		Purpose:    "signin",
		StateHash:  utils.SHA256Hex([]byte(req.State)),
		CookieHash: utils.SHA256Hex([]byte(cookieVal)),
	})
	if err != nil {
		if errors.Is(err, pgx.ErrNoRows) {
			return nil, ErrInvalidOAuthState
		}
		return nil, fmt.Errorf("consume oauth transaction: %w", err)
	}

	gu, err := s.google.ExchangeAndVerify(ctx, "signin", req.Code, oauthTx.PkceVerifier, oauthTx.Nonce)
	if err != nil {
		return nil, ErrInvalidGoogleProof
	}
	if !gu.EmailVerified || gu.Email == "" {
		return nil, ErrInvalidGoogleProof
	}

	// 1. Existing linked Google identity?
	if ident, err := s.q.GetAuthIdentityBySubject(ctx, gu.Subject); err == nil {
		if ident.DeletedAt != nil || ident.Status != "active" {
			return nil, ErrAccountRestricted
		}
		return s.issueLogin(ctx, ident.UserID, false)
	} else if !errors.Is(err, pgx.ErrNoRows) {
		return nil, fmt.Errorf("lookup google identity: %w", err)
	}

	// 2. Email collision with password account? Require explicit linking.
	if _, err := s.q.GetUserByEmail(ctx, gu.Email); err == nil {
		return nil, ErrLinkRequired
	} else if !errors.Is(err, pgx.ErrNoRows) {
		return nil, fmt.Errorf("check email collision: %w", err)
	}

	// 3. Atomically create user + identity + profile + trial + auth_session.
	tx, err := s.pool.Begin(ctx)
	if err != nil {
		return nil, fmt.Errorf("begin google signup tx: %w", err)
	}
	defer func() { _ = tx.Rollback(context.Background()) }()
	qtx := s.q.WithTx(tx)

	user, err := qtx.CreateUser(ctx, repository.CreateUserParams{
		Email:        gu.Email,
		PasswordHash: nil,
	})
	if err != nil {
		if isUniqueViolation(err) {
			// Concurrent request won the race: recheck identity vs email collision.
			_ = tx.Rollback(context.Background())
			if ident, err2 := s.q.GetAuthIdentityBySubject(ctx, gu.Subject); err2 == nil {
				if ident.DeletedAt != nil || ident.Status != "active" {
					return nil, ErrAccountRestricted
				}
				return s.issueLogin(ctx, ident.UserID, false)
			}
			return nil, ErrLinkRequired
		}
		return nil, fmt.Errorf("create google user: %w", err)
	}
	if err := qtx.CreateAuthIdentity(ctx, repository.CreateAuthIdentityParams{
		UserID:          user.ID,
		ProviderSubject: gu.Subject,
	}); err != nil {
		if isUniqueViolation(err) {
			_ = tx.Rollback(context.Background())
			if ident, err2 := s.q.GetAuthIdentityBySubject(ctx, gu.Subject); err2 == nil {
				if ident.DeletedAt != nil || ident.Status != "active" {
					return nil, ErrAccountRestricted
				}
				return s.issueLogin(ctx, ident.UserID, false)
			}
		}
		return nil, fmt.Errorf("create auth identity: %w", err)
	}
	var displayName *string
	if gu.Name != "" {
		n := gu.Name
		if len([]rune(n)) > 80 {
			n = string([]rune(n)[:80])
		}
		displayName = &n
	}
	if err := qtx.CreateUserProfile(ctx, repository.CreateUserProfileParams{
		UserID:      user.ID,
		DisplayName: displayName,
	}); err != nil {
		return nil, fmt.Errorf("create profile: %w", err)
	}
	if err := qtx.EnsureTrialEntitlement(ctx, user.ID); err != nil {
		return nil, fmt.Errorf("create entitlement: %w", err)
	}

	rawRefresh, err := utils.RandomToken(32)
	if err != nil {
		return nil, err
	}
	sessionID, err := qtx.CreateAuthSession(ctx, repository.CreateAuthSessionParams{
		UserID:           user.ID,
		RefreshTokenHash: utils.SHA256Hex([]byte(rawRefresh)),
		ExpiresAt:        time.Now().UTC().Add(s.refreshTTL),
	})
	if err != nil {
		return nil, fmt.Errorf("create auth session: %w", err)
	}
	if err := tx.Commit(ctx); err != nil {
		return nil, fmt.Errorf("commit google signup tx: %w", err)
	}

	accessToken, expiresIn, err := s.tokens.SignAccessToken(user.ID, sessionID)
	if err != nil {
		return nil, err
	}
	return &AuthResult{
		Response: AuthResponse{
			UserID:      user.ID,
			Onboarding:  true,
			AccessToken: accessToken,
			TokenType:   "Bearer",
			ExpiresIn:   expiresIn,
		},
		RefreshToken: rawRefresh,
		Created:      true,
	}, nil
}

func (s *Service) FinishGoogleLink(ctx context.Context, userID, authSessionID uuid.UUID, cookieVal string, req OAuthCallbackRequest) error {
	if s.google == nil || !s.google.Enabled() {
		return oauth.ErrDisabled
	}
	if strings.TrimSpace(cookieVal) == "" || strings.TrimSpace(req.State) == "" || strings.TrimSpace(req.Code) == "" {
		return ErrInvalidOAuthState
	}

	oauthTx, err := s.q.ConsumeOAuthTransaction(ctx, repository.ConsumeOAuthTransactionParams{
		Purpose:    "link",
		StateHash:  utils.SHA256Hex([]byte(req.State)),
		CookieHash: utils.SHA256Hex([]byte(cookieVal)),
	})
	if err != nil {
		if errors.Is(err, pgx.ErrNoRows) {
			return ErrInvalidOAuthState
		}
		return fmt.Errorf("consume link oauth transaction: %w", err)
	}
	if oauthTx.UserID == nil || *oauthTx.UserID != userID || oauthTx.AuthSessionID == nil || *oauthTx.AuthSessionID != authSessionID {
		return ErrLinkMismatch
	}

	gu, err := s.google.ExchangeAndVerify(ctx, "link", req.Code, oauthTx.PkceVerifier, oauthTx.Nonce)
	if err != nil {
		return ErrInvalidGoogleProof
	}
	if !gu.EmailVerified || gu.Email == "" {
		return ErrInvalidGoogleProof
	}

	user, err := s.q.GetUserByID(ctx, userID)
	if err != nil || user.DeletedAt != nil || user.Status != "active" {
		return ErrAccountRestricted
	}
	if strings.ToLower(strings.TrimSpace(user.Email)) != gu.Email {
		return ErrLinkMismatch
	}

	if _, err := s.q.GetAuthIdentityByUserID(ctx, userID); err == nil {
		return ErrAlreadyLinked
	} else if !errors.Is(err, pgx.ErrNoRows) {
		return fmt.Errorf("check user identity: %w", err)
	}
	if err := s.q.CreateAuthIdentity(ctx, repository.CreateAuthIdentityParams{
		UserID:          userID,
		ProviderSubject: gu.Subject,
	}); err != nil {
		if isUniqueViolation(err) {
			return ErrIdentityInUse
		}
		return fmt.Errorf("link google identity: %w", err)
	}
	return nil
}

func (s *Service) issueLogin(ctx context.Context, userID uuid.UUID, created bool) (*AuthResult, error) {
	rawRefresh, err := utils.RandomToken(32)
	if err != nil {
		return nil, err
	}
	sessionID, err := s.q.CreateAuthSession(ctx, repository.CreateAuthSessionParams{
		UserID:           userID,
		RefreshTokenHash: utils.SHA256Hex([]byte(rawRefresh)),
		ExpiresAt:        time.Now().UTC().Add(s.refreshTTL),
	})
	if err != nil {
		return nil, fmt.Errorf("create auth session: %w", err)
	}
	onboarding, err := s.q.GetOnboardingIncomplete(ctx, userID)
	if err != nil {
		if errors.Is(err, pgx.ErrNoRows) {
			onboarding = true
		} else {
			return nil, fmt.Errorf("get onboarding status: %w", err)
		}
	}
	accessToken, expiresIn, err := s.tokens.SignAccessToken(userID, sessionID)
	if err != nil {
		return nil, err
	}
	return &AuthResult{
		Response: AuthResponse{
			UserID:      userID,
			Onboarding:  onboarding,
			AccessToken: accessToken,
			TokenType:   "Bearer",
			ExpiresIn:   expiresIn,
		},
		RefreshToken: rawRefresh,
		Created:      created,
	}, nil
}

func validateCredentials(email, password string, isSignup bool) (string, []utils.FieldError) {
	var fields []utils.FieldError
	normalized := strings.ToLower(strings.TrimSpace(email))
	if normalized == "" {
		fields = append(fields, utils.FieldError{Field: "email", Reason: "Enter an email address."})
	} else if _, err := mail.ParseAddress(normalized); err != nil || len(normalized) > 254 {
		fields = append(fields, utils.FieldError{Field: "email", Reason: "Enter a valid email address."})
	}
	if isSignup {
		if len(password) < 8 || len(password) > 128 {
			fields = append(fields, utils.FieldError{Field: "password", Reason: "Password must be between 8 and 128 characters."})
		}
	}
	return normalized, fields
}

func isUniqueViolation(err error) bool {
	var pgErr *pgconn.PgError
	return errors.As(err, &pgErr) && pgErr.Code == "23505"
}
