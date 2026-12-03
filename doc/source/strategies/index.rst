Strategies
==========

.. toctree::
   :glob:
   :maxdepth: 1

   ./*

Strategies status matrix
------------------------

The status of each strategy reflects how thoroughly it is verified:

* **Supported**: covered by unit tests and by tempest scenario tests that are
  executed in the check and gate pipelines.
* **Experimental**: functional, but not continuously verified in CI. It may
  change or be removed in a future release.
* **Deprecated**: scheduled for removal. Refer to the strategy page for the
  release in which it will be removed.

    .. list-table::
       :widths: 33 33 34
       :header-rows: 1

       * - Strategy Name
         - Status
         - Testing
       * - :doc:`actuation`
         - Supported
         - Unit, Integration
       * - :doc:`basic-server-consolidation`
         - Supported
         - Unit, Integration
       * - :doc:`host_maintenance`
         - Supported
         - Unit, Integration
       * - :doc:`node_resource_consolidation`
         - Supported
         - Unit, Integration
       * - :doc:`noisy_neighbor`
         - Deprecated
         - Unit
       * - :doc:`outlet_temp_control`
         - Deprecated
         - Unit
       * - :doc:`saving_energy`
         - Deprecated
         - Unit
       * - :doc:`storage_capacity_balance`
         - Experimental
         - Unit, Integration (disabled - bug 2122430)
       * - :doc:`uniform_airflow`
         - Deprecated
         - Unit
       * - :doc:`vm_workload_consolidation`
         - Supported
         - Unit, Integration
       * - :doc:`workload-stabilization`
         - Supported
         - Unit, Integration
       * - :doc:`workload_balance`
         - Supported
         - Unit, Integration
       * - :doc:`zone_migration`
         - Supported
         - Unit, Integration
