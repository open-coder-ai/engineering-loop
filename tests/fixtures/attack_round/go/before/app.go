// Package sample formats report titles.
package sample

import "strings"

// Title returns the heading for a report.
func Title(name string) string {
	return "Report: " + strings.TrimSpace(name)
}
