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
