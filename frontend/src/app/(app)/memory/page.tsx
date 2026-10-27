export default function MemoryPage() {
  return (
    <section aria-labelledby="memory-title" className="max-w-2xl">
      <h1 id="memory-title" className="text-lg font-semibold">
        Memory
      </h1>
      <p className="mt-2 text-slate-600">
        Saved memories (facts you ask the analyst to remember) will appear here, where you can review
        and delete them. Long-term memory arrives in a later milestone; nothing is stored yet.
      </p>
    </section>
  );
}
