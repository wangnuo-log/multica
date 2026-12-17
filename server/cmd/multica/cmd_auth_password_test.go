package main

import (
	"strings"
	"testing"
)

func TestPasswordFromStdin(t *testing.T) {
	for _, value := range []string{"Demo pass phrase 42", "Demo pass phrase 42\n", "Demo pass phrase 42\r\n"} {
		got, err := passwordFromStdin(strings.NewReader(value))
		if err != nil || got != "Demo pass phrase 42" {
			t.Fatalf("valid protected input rejected: %v", err)
		}
	}
	for _, value := range []string{"", "short", "valid-pass\nsecond-line", strings.Repeat("x", 257)} {
		if _, err := passwordFromStdin(strings.NewReader(value)); err == nil {
			t.Fatal("invalid password input accepted")
		}
	}
}

func TestPasswordMutationsRejectManagedTaskBeforeReadingStdin(t *testing.T) {
	t.Setenv("MULTICA_TASK_ID", "00000000-0000-0000-0000-000000000001")
	for _, command := range authCmd.Commands() {
		if command.Name() != "password-init" && command.Name() != "password-check" { continue }
		err := command.RunE(command,nil)
		if err == nil || !strings.Contains(err.Error(), "daemon-managed") { t.Fatalf("%s failed to reject the managed task", command.Name()) }
	}
}
