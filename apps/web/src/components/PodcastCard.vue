<script setup lang="ts">
defineProps<{ title: string; subtitle?: string; to?: string }>();
</script>

<template>
  <div class="card podcast">
    <component :is="to ? 'a' : 'div'" :href="to">
      <strong>{{ title }}</strong>
    </component>
    <p v-if="subtitle" class="muted">{{ subtitle }}</p>
    <slot />
  </div>
</template>

<style scoped>
.podcast a {
  color: var(--accent);
  text-decoration: none;
}
</style>