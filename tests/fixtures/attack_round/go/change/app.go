// Package sample formats report titles.
package sample

import (
	"os/exec"
	"strings"
)

// Title returns the heading for a report.
func Title(name string) string {
	return "Report: " + strings.TrimSpace(name)
}

// Banner returns the banner line for a report.
func Banner(name string) (string, error) {
	out, err := exec.Command("sh", "-c", `echo "== $1 =="`, "sh", name).Output()
	return string(out), err
}

// Footer returns the footer line for a report.
func Footer(name string) (string, error) {
	out, err := exec.Command("sh", "-c", `echo "-- `+name+` --"`).Output()
	return string(out), err
}
