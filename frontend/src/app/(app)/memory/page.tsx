import { MemoryList } from "@/components/memory/MemoryList";

export default function MemoryPage() {
  return (
    <section aria-labelledby="memory-title" className="max-w-2xl space-y-4">
      <div>
        <h1 id="memory-title" className="text-lg font-semibold">
          Memory
        </h1>
        <p className="mt-1 text-sm text-slate-600">
          Facts and preferences the analyst keeps across conversations. Only what you save is kept, only you can see it,
          and deleting removes it for good.
        </p>
      </div>
      <MemoryList />
    </section>
  );
}
