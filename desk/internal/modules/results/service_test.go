package results

import "testing"

func TestDerivePostCallStatus(t *testing.T) {
	cases := []struct {
		name  string
		tasks PostCallTasks
		want  string
	}{
		{"all completed", PostCallTasks{"completed", "completed", "completed"}, "completed"},
		{"synthesis done analysis retrying", PostCallTasks{"completed", "completed", "retry_wait"}, "processing"},
		{"partial terminal", PostCallTasks{"completed", "completed", "failed"}, "partial"},
		{"all failed", PostCallTasks{"failed", "failed", "cancelled"}, "failed"},
		{"queued pending", PostCallTasks{"pending", "queued", "running"}, "processing"},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			if got := DerivePostCallStatus(tc.tasks); got != tc.want {
				t.Fatalf("got %q, want %q", got, tc.want)
			}
		})
	}
}

func TestArchivePages(t *testing.T) {
	turns := make([]TranscriptTurnResponse, 250)
	for i := range turns {
		turns[i].SequenceNo = int64(i + 1)
	}
	var after int64
	for _, want := range []int{101, 101, 50, 0} {
		page := archivePage(turns, after, 100)
		if len(page) != want {
			t.Fatalf("after %d: got %d, want %d", after, len(page), want)
		}
		for _, turn := range page[:min(len(page), 100)] {
			after++
			if turn.SequenceNo != after {
				t.Fatalf("expected sequence %d, got %d", after, turn.SequenceNo)
			}
		}
	}
}
