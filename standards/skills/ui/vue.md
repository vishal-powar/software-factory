Vue:
- Follow the project's API style (Composition API with <script setup>, or Options API) and folder layout.
- v-model for inputs; computed() for filtered/sorted lists; data fetching in the existing api/composable module.
- :key by id in v-for; small components with props down, events up.
- Tests: @vue/test-utils mount + find by text/role; await nextTick after changes.
