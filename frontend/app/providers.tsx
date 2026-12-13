"use client";

import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { ReactNode, useEffect, useState } from "react";

import { consoleAccessCode } from "@/lib/api";

export function Providers({ children }: { children: ReactNode }) {
  // A hosted console's access link may land on a page that never calls the API (the home page): keep its code now.
  useEffect(() => {
    consoleAccessCode();
  }, []);

  const [queryClient] = useState(
    () =>
      new QueryClient({
        defaultOptions: {
          queries: {
            retry: 1,
            refetchOnWindowFocus: false,
          },
        },
      })
  );

  return <QueryClientProvider client={queryClient}>{children}</QueryClientProvider>;
}
