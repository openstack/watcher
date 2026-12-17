============
Integrations
============

The following table provides an Integration status with different services
which Watcher interact with. Some integrations are marked as Supported,
while others as Experimental due to the lack of testing and a proper
documentations.

Integration Status Matrix
-------------------------

    .. list-table::
       :widths: 20 20 20 20
       :header-rows: 1

       * - Service Name
         - Integration Status
         - Documentation
         - Testing
       * - :ref:`Cinder <cinder_integration>`
         - Supported
         - Minimal
         - Unit
       * - :ref:`Ironic <ironic_integration>`
         - Deprecated
         - Minimal
         - Unit
       * - :ref:`Keystone <keystone_integration>`
         - Supported
         - Minimal
         - Integration
       * - :ref:`Nova <nova_integration>`
         - Supported
         - Minimal
         - Unit and Integration
       * - :ref:`Placement <placement_integration>`
         - Supported
         - Minimal
         - Unit and Integration

.. note::
   Minimal documentation covers only basic configuration and, if available,
   how to enable notifications.

.. _cinder_integration:

Cinder
^^^^^^
The OpenStack Block Storage service integration includes a cluster data
model collector that creates a in-memory representation of the storage
resources, strategies that propose solutions based on storage capacity
and Actions that perform volume migration.

.. _ironic_integration:

Ironic
^^^^^^
The Bare Metal service integration includes a data model collector that
creates an in-memory representation of Ironic resources and Actions that
allows the management of the power state of nodes. This integration is
deprecated and will be removed in the 2027.2 release. The
``python-ironicclient`` package is no longer installed by default; to keep
using this integration, install the ``ironic`` extra:
``pip install python-watcher[ironic]``.

.. _keystone_integration:

Keystone
^^^^^^^^
The Identity service integration includes authentication with other services
and retrieving information about domains, projects and users.

.. _nova_integration:

Nova
^^^^
Nova service integration includes a cluster data model collector that creates
an in-memory representation of the compute resources available in the cloud,
strategies that propose solutions based on available resources and Actions
that perform instance migrations.

.. _placement_integration:

Placement
^^^^^^^^^
Placement integration allows Watcher to track resource provider inventories
and usages information, building a in-memory representation of those resources
that can be used by strategies when calculating new solutions.

