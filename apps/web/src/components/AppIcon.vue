<script setup lang="ts">
import { iconPaths, type IconName } from "../ui/icons";

withDefaults(defineProps<{ name: IconName; size?: number }>(), { size: 20 });
</script>

<template>
  <svg
    :width="size" :height="size" viewBox="0 0 24 24" aria-hidden="true"
    :fill="name === 'play' || name === 'pause' ? 'currentColor' : 'none'"
    stroke="currentColor" :stroke-width="name === 'brand' ? 2.2 : 1.65"
    stroke-linecap="round" stroke-linejoin="round" class="app-icon"
  ><path :d="iconPaths[name]" /></svg>
</template>

<style scoped>
.app-icon { display: inline-block; flex-shrink: 0; vertical-align: middle; }
</style>
