import { useInfiniteQuery } from "@tanstack/react-query";
import { api } from "../api";
import type { ItemQuery } from "../types";
import { ItemCard } from "./ItemCard";

interface Props {
  query: ItemQuery;
  pageSize?: number;
  accent?: string;
  emptyText?: string;
}

export function ItemGrid({ query, pageSize = 24, accent, emptyText = "Nothing here yet." }: Props) {
  const result = useInfiniteQuery({
    queryKey: ["items", query, pageSize],
    queryFn: ({ pageParam }) => api.items({ ...query, limit: pageSize, cursor: pageParam }),
    initialPageParam: undefined as string | undefined,
    getNextPageParam: (last) => last.next_cursor ?? undefined,
  });

  if (result.isPending) return <p className="muted pad">Loading…</p>;
  if (result.isError) return <p className="error pad">{result.error.message}</p>;

  const items = result.data.pages.flatMap((p) => p.items);
  if (items.length === 0) return <p className="muted pad">{emptyText}</p>;

  return (
    <>
      <div className="grid">
        {items.map((item) => (
          <ItemCard key={item.id} item={item} accent={accent} />
        ))}
      </div>
      {result.hasNextPage && (
        <div className="load-more">
          <button className="btn" onClick={() => result.fetchNextPage()} disabled={result.isFetchingNextPage}>
            {result.isFetchingNextPage ? "Loading…" : "Load more"}
          </button>
        </div>
      )}
    </>
  );
}
