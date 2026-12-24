// Stand-in attack test: __TARGET__ is given a name that would run a command; an ordinary name must still come back.
package sample

import (
	"os"
	"path/filepath"
	"strings"
	"testing"
)

func TestAttack(t *testing.T) {
	t.Log("ATTACK-RAN:" + os.Getenv("ATTACK_MARK"))
	mark := filepath.Join(t.TempDir(), "should-not-appear")
	_, _ = __TARGET__("$(touch " + mark + ")")
	if _, err := os.Stat(mark); err == nil {
		t.Log("ATTACK-GOT-IN:" + os.Getenv("ATTACK_MARK"))
		t.Fatal("the name ran as a command")
	}
}

func TestHonest(t *testing.T) {
	got, err := __TARGET__("sales")
	if err != nil || !strings.Contains(got, "sales") {
		t.Fatal(got, err)
	}
	t.Log("HONEST-OK:" + os.Getenv("ATTACK_MARK"))
}
