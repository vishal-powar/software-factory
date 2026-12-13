<script setup lang="ts">
import { onMounted, ref } from "vue";
import { api } from "./api";
import { UiAlert, UiBadge, UiCard, UiLoading, UiPage, UiPageHeader, UiSection } from "./ui/ui";

const health = ref<{ status: string } | null>(null);
const error = ref<string | null>(null);

onMounted(async () => {
  try { health.value = await api<{ status: string }>("/health"); }
  catch (e) { error.value = e instanceof Error ? e.message : String(e); }
});
</script>

<template>
  <div class="ui-app">
    <header class="ui-topbar"><span class="ui-brand">{{ "{{app_name}}" }}</span></header>
    <UiPage>
      <UiPageHeader title="{{app_name}}" subtitle="Welcome" />
      <UiSection title="Status">
        <UiCard>
          <UiAlert v-if="error" tone="danger">Backend not reachable: {{ error }}</UiAlert>
          <UiLoading v-else-if="!health" label="Checking the backend…" />
          <p v-else>Backend <UiBadge tone="success">{{ health.status }}</UiBadge></p>
        </UiCard>
      </UiSection>
    </UiPage>
  </div>
</template>
