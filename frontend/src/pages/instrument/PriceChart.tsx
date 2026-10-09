import { useState } from "react";
import { CartesianGrid, ComposedChart, Line, ReferenceDot, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import type { Transaction } from "../../api/client";
import { usePrices } from "../../api/queries";
import { Card } from "../../components/Card";
import { RangeButtons } from "../../components/RangeButtons";
import { EmptyState, ErrorState, Skeleton } from "../../components/States";
import { compactINR, placeMarkers, toPriceSeries, tradeMarkers } from "../../lib/chart";
import { formatDate, type Range, rangeStart, todayInIndia } from "../../lib/dates";

export function PriceChart({ instrumentId, transactions }: { instrumentId: string; transactions: Transaction[] }) {
  const [range, setRange] = useState<Range>("1Y");
  const from = rangeStart(range, todayInIndia());
  const prices = usePrices(instrumentId, from);
  const series = toPriceSeries(prices.data ?? []);
  const markers = placeMarkers(tradeMarkers(transactions, from), series);

  return (
    <Card title="Price history">
      <div className="mb-3 flex items-center justify-between">
        <p className="text-xs text-slate-500">
          <span className="text-emerald-600">●</span> Buy <span className="ml-2 text-rose-600">●</span> Sell
        </p>
        <RangeButtons value={range} onChange={setRange} />
      </div>
      {prices.isPending && <Skeleton className="h-64" />}
      {prices.isError && <ErrorState error={prices.error} onRetry={() => prices.refetch()} />}
      {prices.data?.length === 0 && <EmptyState title="No prices in this range" />}
      {prices.data && prices.data.length > 0 && (
        <div className="h-64">
          <ResponsiveContainer width="100%" height="100%">
            <ComposedChart data={series}>
              <CartesianGrid strokeDasharray="3 3" className="stroke-slate-200 dark:stroke-slate-800" />
              <XAxis dataKey="date" tickFormatter={(d: string) => formatDate(d).slice(3)} minTickGap={40} />
              <YAxis tickFormatter={compactINR} width={72} domain={["auto", "auto"]} />
              <Tooltip labelFormatter={(d) => formatDate(String(d))} />
              <Line type="monotone" dataKey="close" name="Close" stroke="#0369a1" dot={false} />
              {markers.map((m) => (
                <ReferenceDot key={m.id} x={m.date} y={m.price} r={5}
                  fill={m.kind === "BUY" ? "#059669" : "#e11d48"} stroke="white" ifOverflow="extendDomain" />
              ))}
            </ComposedChart>
          </ResponsiveContainer>
        </div>
      )}
    </Card>
  );
}
