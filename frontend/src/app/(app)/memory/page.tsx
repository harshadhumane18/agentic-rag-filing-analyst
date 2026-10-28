import { MemoryList } from "@/components/memory/MemoryList";
import { PageHead } from "@/components/ui";

export default function MemoryPage() {
  return (
    <section aria-labelledby="memory-title" className="max-w-3xl">
      <PageHead id="memory-title" title="Memory">
        Facts and preferences the analyst keeps across conversations. Only what you save is kept, only you can see it, and deleting removes it
        for good. Say &ldquo;Remember that…&rdquo; in chat to add one from a conversation.
      </PageHead>
      <MemoryList />
    </section>
  );
}
