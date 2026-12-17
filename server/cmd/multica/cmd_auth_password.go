package main

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"os"
	"strings"

	"github.com/multica-ai/multica/server/internal/auth"
	"github.com/multica-ai/multica/server/internal/cli"
	"github.com/spf13/cobra"
)

func passwordFromStdin(reader io.Reader) (string, error) {
	data, err := io.ReadAll(io.LimitReader(reader, 258))
	if err != nil {
		return "", fmt.Errorf("could not read protected password input")
	}
	password := strings.TrimSuffix(strings.TrimSuffix(string(data), "\n"), "\r")
	if strings.ContainsAny(password, "\r\n") {
		return "", fmt.Errorf("password input must contain one line")
	}
	if err := auth.ValidatePassword(password); err != nil {
		return "", err
	}
	return password, nil
}

func init() {
	initialize := &cobra.Command{Use: "password-init", Short: "Enroll the designated self-host account using the current personal token; password from stdin", Args: cobra.NoArgs,
		RunE: func(cmd *cobra.Command, args []string) error {
			if err := requireHumanLocalCommand("password initialization"); err != nil {
				return err
			}
			password, err := passwordFromStdin(os.Stdin)
			if err != nil {
				return err
			}
			client := cli.NewAPIClient(resolveLoginTokenServerURL(cmd), "", resolveToken(cmd))
			ctx, cancel := cli.APIContext(context.Background())
			defer cancel()
			var result struct {
				Initialized bool `json:"initialized"`
			}
			if err := client.PostJSON(ctx, "/api/me/password/bootstrap", map[string]string{"password": password}, &result); err != nil {
				return fmt.Errorf("password enrollment failed; existing credentials were not replaced: %w", err)
			}
			return json.NewEncoder(os.Stdout).Encode(result)
		}}
	check := &cobra.Command{Use: "password-check", Short: "Verify email/password from protected stdin without replacing the saved CLI token", Args: cobra.NoArgs,
		RunE: func(cmd *cobra.Command, args []string) error {
			if err := requireHumanLocalCommand("password verification"); err != nil {
				return err
			}
			email, _ := cmd.Flags().GetString("email")
			email, err := auth.NormalizePasswordEmail(email)
			if err != nil {
				return err
			}
			password, err := passwordFromStdin(os.Stdin)
			if err != nil {
				return err
			}
			client := cli.NewAPIClient(resolveLoginTokenServerURL(cmd), "", "")
			ctx, cancel := cli.APIContext(context.Background())
			defer cancel()
			var result struct {
				Token string `json:"token"`
				User  struct {
					ID    string `json:"id"`
					Email string `json:"email"`
				} `json:"user"`
			}
			if err := client.PostJSON(ctx, "/auth/password", map[string]string{"email": email, "password": password}, &result); err != nil {
				return fmt.Errorf("password verification failed: %w", err)
			}
			if result.Token == "" || result.User.ID == "" || !strings.EqualFold(result.User.Email, email) {
				return fmt.Errorf("invalid password login response")
			}
			sessionClient := cli.NewAPIClient(resolveLoginTokenServerURL(cmd), "", result.Token)
			var me struct {
				ID string `json:"id"`
			}
			if err := sessionClient.GetJSON(ctx, "/api/me", &me); err != nil {
				return fmt.Errorf("password session was rejected: %w", err)
			}
			if me.ID != result.User.ID {
				return fmt.Errorf("password session identity mismatch")
			}
			var status struct {
				Enabled bool `json:"enabled"`
				IsAdmin bool `json:"is_admin"`
			}
			if err := sessionClient.GetJSON(ctx, "/api/me/password", &status); err != nil {
				return fmt.Errorf("password account settings were rejected: %w", err)
			}
			return json.NewEncoder(os.Stdout).Encode(map[string]any{"authenticated": true, "email": result.User.Email, "session_verified": true, "password_settings_available": status.Enabled, "password_admin": status.IsAdmin})
		}}
	check.Flags().String("email", "", "Account email")
	mode := &cobra.Command{Use: "password-mode", Short: "Inspect the self-host login mode", Args: cobra.NoArgs,
		RunE: func(cmd *cobra.Command, args []string) error {
			client := cli.NewAPIClient(resolveLoginTokenServerURL(cmd), "", "")
			ctx, cancel := cli.APIContext(context.Background())
			defer cancel()
			var config struct {
				PasswordLogin  bool   `json:"password_login"`
				AllowSignup    bool   `json:"allow_signup"`
				GoogleClientID string `json:"google_client_id"`
			}
			if err := client.GetJSON(ctx, "/api/config", &config); err != nil {
				return err
			}
			result := map[string]bool{"password_login": config.PasswordLogin, "allow_signup": config.AllowSignup, "google_login": config.GoogleClientID != ""}
			verify, _ := cmd.Flags().GetBool("verify-legacy-disabled")
			if verify {
				if !config.PasswordLogin {
					return fmt.Errorf("password mode is not enabled; legacy login probes were not sent")
				}
				email, _ := cmd.Flags().GetString("email")
				email, err := auth.NormalizePasswordEmail(email)
				if err != nil {
					return err
				}
				for _, path := range []string{"/auth/send-code", "/auth/verify-code"} {
					err := client.PostJSON(ctx, path, map[string]string{"email": email, "code": "000000"}, nil)
					var status *cli.HTTPError
					if !errors.As(err, &status) || status.StatusCode != 403 {
						return fmt.Errorf("legacy login was not explicitly rejected at %s", path)
					}
				}
				result["legacy_email_codes_rejected"] = true
			}
			return json.NewEncoder(os.Stdout).Encode(result)
		}}
	mode.Flags().Bool("verify-legacy-disabled", false, "Verify password mode rejects requesting and using email codes")
	mode.Flags().String("email", "", "Own account email for the disabled-code checks")
	authCmd.AddCommand(initialize, check, mode)
}
