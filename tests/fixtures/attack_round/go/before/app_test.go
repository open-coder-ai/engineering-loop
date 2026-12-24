// Tests for package sample.
package sample

import "testing"

// TestTitle checks the happy path.
func TestTitle(t *testing.T) {
	if got := Title(" sales "); got != "Report: sales" {
		t.Fatalf("got %q", got)
	}
}
