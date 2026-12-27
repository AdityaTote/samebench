"use client";

import Link from "next/link";
import { Failure } from "@/components/ui";
import { formatDuration, useUsage, useUsageEvents } from "@/hooks/sessions";
import { sessionPath } from "@/sdk/sessions";

const date = new Intl.DateTimeFormat(undefined, {
  dateStyle: "medium",
  timeStyle: "short",
});

export function Usage() {
  const allowance = useUsage();
  const events = useUsageEvents();
  const plan = allowance.data;
  const history = events.data?.pages.flatMap((page) => page.items);
  return (
    <>
      <section className="grid gap-4">
        <h2>{plan ? `${plan.plan_name} plan` : "Plan & usage"}</h2>
        {allowance.isPending && <output>Loading allowance…</output>}
        {allowance.error && (
          <Failure
            error={allowance.error}
            retry={() => void allowance.refetch()}
          />
        )}
        {plan && (
          <>
            <p className="font-reading text-3xl font-semibold text-board sm:text-4xl">
              {formatDuration(plan.remaining_seconds)} left
            </p>
            {plan.voice_limit_seconds > 0 && (
              <progress
                aria-label="Connected time used"
                className="h-2 w-full overflow-hidden rounded-full bg-selected accent-board [&::-moz-progress-bar]:bg-board [&::-webkit-progress-bar]:bg-selected [&::-webkit-progress-value]:rounded-full [&::-webkit-progress-value]:bg-board"
                max={plan.voice_limit_seconds}
                value={plan.voice_limit_seconds - plan.remaining_seconds}
              />
            )}
            <dl className="grid grid-cols-2 items-baseline gap-3 text-sm sm:grid-cols-3">
              <div>
                <dt className="muted">Allowance</dt>
                <dd>{formatDuration(plan.voice_limit_seconds)}</dd>
              </div>
              <div>
                <dt className="muted">Settled time</dt>
                <dd>{formatDuration(plan.voice_used_seconds)}</dd>
              </div>
              <div>
                <dt className="muted">Current session</dt>
                <dd>{formatDuration(plan.active_duration_seconds)}</dd>
              </div>
            </dl>
            {plan.expires_at && (
              <p className="meta">
                {Date.parse(plan.expires_at) <= Date.now()
                  ? "Expired"
                  : "Expires"}
                : {date.format(new Date(plan.expires_at))}
              </p>
            )}
            <p className="meta">
              Time is shared across workspaces. Only connected time counts.
            </p>
          </>
        )}
      </section>
      <section className="grid gap-4">
        <h2>Connected-time history</h2>
        {events.isPending && <output>Loading usage history…</output>}
        {history?.length === 0 && (
          <p className="panel muted p-5">No settled sessions yet.</p>
        )}
        {history && history.length > 0 && (
          <ul className="panel">
            {history.map((event, index) => (
              <li
                className="row flex-wrap justify-between gap-2"
                key={`${event.session_id ?? event.occurred_at}-${index}`}
              >
                <div>
                  {event.workspace_id && event.session_id ? (
                    <Link
                      className="text-link"
                      href={sessionPath(event.workspace_id, event.session_id)}
                    >
                      View session
                    </Link>
                  ) : (
                    <span>Session</span>
                  )}
                  <p className="meta">
                    {date.format(new Date(event.occurred_at))}
                  </p>
                </div>
                <strong>{formatDuration(event.quantity)}</strong>
              </li>
            ))}
          </ul>
        )}
        {events.error && (
          <Failure
            error={events.error}
            retry={() =>
              void (events.isFetchNextPageError
                ? events.fetchNextPage()
                : events.refetch())
            }
          />
        )}
        {events.hasNextPage && !events.isFetchNextPageError && (
          <button
            type="button"
            className="button secondary justify-self-start"
            disabled={events.isFetching}
            onClick={() => void events.fetchNextPage()}
          >
            {events.isFetchingNextPage ? "Loading…" : "Load more usage"}
          </button>
        )}
      </section>
    </>
  );
}
