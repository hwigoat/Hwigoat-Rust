package main

import "testing"

// Executed against unmodified generated dated delivery parsers, never built
// into the application. The user-facing name is independent of the wire ID.
func TestEmptyQueueNaming(t *testing.T) {
	for _, tag := range []string{"1.2.6", "1.2.6a", "1.2.6b", "1.2.7", "1.3.0", "1.3.0_pb", "1.3.0b_pb"} {
		if _, ok := releaseTagVersion(tag); ok {
			t.Fatal("unexpected candidate", tag)
		}
	}
	id, ok := releaseTagVersion("261214_1.2.6")
	if !ok || id != "261214_1.2.6" || !newer(id, deploymentID) || newer(deploymentID, id) {
		t.Fatal("unexpected order", deploymentID, id)
	}
	t.Log("stock parser", deploymentID, "rejects undated no-v tags, accepts only the proposed compatibility ID among tested candidates")
}
