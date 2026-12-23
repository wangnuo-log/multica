package main

import (
	"os"
	"testing"
)

func TestMeetingStorageDisabledOrInvalid(t *testing.T) {
	for _, raw := range []string{"", "0", "false", "true", "2", " 1"} {
		enabled, err := meetingStorageEnabled(t.Context(), nil, raw)
		if enabled || (err != nil) != (raw != "" && raw != "0") {
			t.Fatalf("option %q returned %t, %v", raw, enabled, err)
		}
	}
}

// Run only against an isolated integration fixture with the candidate SQL.
func TestMeetingStoragePrepared(t *testing.T) {
	if os.Getenv("MEETING_PROBE") != "synthetic" {
		t.Skip("requires isolated meeting fixture")
	}
	enabled, err := meetingStorageEnabled(t.Context(), testPool, "1")
	if err != nil || !enabled {
		t.Fatalf("prepared storage: enabled=%t, err=%v", enabled, err)
	}
}
